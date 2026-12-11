"""Data model.

ImportBatch  one uploaded CSV, and the state of the theme-finding job for it
Review       one app-store review, exactly as imported
Theme        a top-level topic found by the LLM (e.g. "Delivery")
SubTheme     a narrower topic inside a theme (e.g. "Delivery Time")
Mention      "review X talks about sub-theme Y with sentiment Z"; a review can have several

A review whose analysis finished with no mentions has no real content: it is exported as NONE.
"""
from django.db import models


class ImportBatch(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending"          # imported, waiting for the worker
        DISCOVERING = "discovering"  # the LLM is proposing the list of themes
        CLASSIFYING = "classifying"  # the LLM is labelling reviews against those themes
        DONE = "done"
        FAILED = "failed"

    filename = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    error = models.TextField(blank=True)
    total = models.PositiveIntegerField(default=0)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]


class Review(models.Model):
    review_id = models.CharField(max_length=64, unique=True)
    batch = models.ForeignKey(ImportBatch, on_delete=models.CASCADE, related_name="reviews")
    date = models.DateField(null=True, blank=True, db_index=True)
    city = models.CharField(max_length=100, blank=True, db_index=True)
    platform = models.CharField(max_length=50, blank=True, db_index=True)
    rating = models.PositiveSmallIntegerField(null=True, blank=True, db_index=True)
    text = models.TextField(blank=True)
    analyzed = models.BooleanField(default=False, db_index=True)

    class Meta:
        ordering = ["-date", "review_id"]

    def __str__(self):
        return self.review_id


class Theme(models.Model):
    name = models.CharField(max_length=100, unique=True)
    description = models.TextField(blank=True)
    # True when the theme was not in the first list and was proposed while labelling reviews.
    emerging = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.name


class SubTheme(models.Model):
    theme = models.ForeignKey(Theme, on_delete=models.CASCADE, related_name="sub_themes")
    name = models.CharField(max_length=100)
    description = models.TextField(blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["theme", "name"], name="uniq_subtheme_per_theme")]

    def __str__(self):
        return f"{self.theme.name} / {self.name}"


class Mention(models.Model):
    class Sentiment(models.TextChoices):
        POSITIVE = "positive"
        NEGATIVE = "negative"
        NEUTRAL = "neutral"

    review = models.ForeignKey(Review, on_delete=models.CASCADE, related_name="mentions")
    sub_theme = models.ForeignKey(SubTheme, on_delete=models.CASCADE, related_name="mentions")
    sentiment = models.CharField(max_length=10, choices=Sentiment.choices)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["review", "sub_theme"], name="uniq_mention")]
        indexes = [models.Index(fields=["sentiment"])]
