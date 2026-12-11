"""Tests for the parts that matter most: import, label export, the pipeline's bookkeeping and
the /api/ask guarantee that numbers come from the database. The LLM is always faked."""
import csv
import io
import os
from unittest import mock

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from reviews import ask, pipeline
from reviews.models import ImportBatch, Mention, Review, SubTheme, Theme

CSV_HEADER = "review_id,date,city,platform,rating,review_text\n"
SAMPLE = CSV_HEADER + (
    'R1,2026-09-01,Pune,android,1,"Food was cold and the rider was rude"\n'
    'R2,2026-10-02,Delhi,ios,5,"Super quick delivery"\n'
    "R3,2026-10-03,Delhi,ios,3,👍\n"
)
WITH_KEY = mock.patch.dict(os.environ, {"OPENAI_API_KEY": "test"})
NO_KEY = mock.patch.dict(os.environ, {k: "" for k in ["OPENAI_API_KEY", "ANTHROPIC_API_KEY", "GEMINI_API_KEY", "GROQ_API_KEY"]})


def upload(client, text, name="reviews.csv"):
    return client.post("/api/import", {"file": SimpleUploadedFile(name, text.encode(), "text/csv")})


def label(review_id, *triples):
    """Attach (theme, sub_theme, sentiment) mentions to a review and mark it analysed."""
    review = Review.objects.get(review_id=review_id)
    for theme, sub, sentiment in triples:
        t, _ = Theme.objects.get_or_create(name=theme)
        s, _ = SubTheme.objects.get_or_create(theme=t, name=sub)
        Mention.objects.create(review=review, sub_theme=s, sentiment=sentiment)
    review.analyzed = True
    review.save()


class ImportTests(TestCase):
    def test_import_stores_reviews_and_queues_a_batch(self):
        resp = upload(self.client, SAMPLE)
        self.assertEqual(resp.status_code, 202)
        self.assertEqual(resp.json()["imported"], 3)
        r = Review.objects.get(review_id="R1")
        self.assertEqual((r.city, r.platform, r.rating, str(r.date)), ("Pune", "android", 1, "2026-09-01"))
        self.assertEqual(ImportBatch.objects.get().status, ImportBatch.Status.PENDING)

    def test_missing_column_is_rejected(self):
        resp = upload(self.client, "review_id,review_text\nR1,hi\n")
        self.assertEqual(resp.status_code, 400)
        self.assertIn("Missing column", resp.json()["error"])
        self.assertEqual(Review.objects.count(), 0)

    def test_duplicates_are_skipped(self):
        upload(self.client, SAMPLE)
        resp = upload(self.client, SAMPLE)
        self.assertEqual(resp.json()["imported"], 0)
        self.assertEqual(resp.json()["skipped_duplicates"], 3)
        self.assertEqual(Review.objects.count(), 3)

    def test_bom_and_bad_values_are_tolerated(self):
        text = "﻿" + CSV_HEADER + "R9,not-a-date,Pune,Android,9,hello there\n"
        self.assertEqual(upload(self.client, text).status_code, 202)
        r = Review.objects.get(review_id="R9")
        self.assertIsNone(r.date)
        self.assertIsNone(r.rating)
        self.assertEqual(r.platform, "android")


class ExportTests(TestCase):
    def setUp(self):
        upload(self.client, SAMPLE)

    def test_202_while_processing(self):
        with WITH_KEY:
            self.assertEqual(self.client.get("/api/export/labels.csv").status_code, 202)

    def test_non_200_without_key(self):
        with NO_KEY:
            resp = self.client.get("/api/export/labels.csv")
        self.assertEqual(resp.status_code, 503)
        self.assertIn("No LLM key", resp.json()["error"])

    def test_csv_shape_one_row_per_review_theme(self):
        label("R1", ("Food Quality", "Temperature", "negative"), ("Delivery", "Rider Behaviour", "negative"))
        label("R2", ("Delivery", "Delivery Time", "positive"))
        label("R3")  # analysed, nothing found -> NONE
        ImportBatch.objects.update(status=ImportBatch.Status.DONE)

        resp = self.client.get("/api/export/labels.csv")
        self.assertEqual(resp.status_code, 200)
        rows = list(csv.reader(io.StringIO(resp.content.decode())))
        self.assertEqual(rows[0], ["review_id", "theme", "sub_theme", "sentiment"])
        self.assertEqual(rows[1:], [
            ["R1", "Delivery", "Rider Behaviour", "negative"],
            ["R1", "Food Quality", "Temperature", "negative"],
            ["R2", "Delivery", "Delivery Time", "positive"],
            ["R3", "NONE", "NONE", "neutral"],
        ])

    def test_negative_wins_when_one_theme_has_mixed_sub_themes(self):
        label("R1", ("Food Quality", "Taste", "positive"), ("Food Quality", "Temperature", "negative"))
        label("R2")
        label("R3")
        rows = list(csv.reader(io.StringIO(self.client.get("/api/export/labels.csv").content.decode())))
        self.assertIn(["R1", "Food Quality", "Temperature", "negative"], rows)
        self.assertEqual(sum(r[0] == "R1" for r in rows), 1)


class PipelineTests(TestCase):
    def fake_llm(self, system, user, **kwargs):
        if system == pipeline.DISCOVER_SYSTEM:
            return {"themes": [
                {"name": "Delivery", "sub_themes": [{"name": "Delivery Time"}, {"name": "Rider Behaviour"}]},
                {"name": "Food Quality", "sub_themes": [{"name": "Temperature"}, {"name": "Unused"}]},
            ]}
        return {"results": [
            {"id": "R1", "labels": [
                {"theme": "food quality", "sub_theme": "Temperature", "sentiment": "negative"},  # case differs
                {"theme": "Delivery", "sub_theme": "Rider Behaviour", "sentiment": "NEGATIVE"},
            ]},
            {"id": "R2", "labels": [{"theme": "Grocery", "sub_theme": "Stock", "sentiment": "positive", "new": True}]},
        ]}

    @WITH_KEY
    def test_run_batch_labels_reviews_and_finds_new_themes(self):
        upload(self.client, SAMPLE)
        batch = ImportBatch.objects.get()
        with mock.patch("reviews.llm.complete_json", side_effect=self.fake_llm) as fake:
            pipeline.run_batch(batch)
        batch.refresh_from_db()
        self.assertEqual(batch.status, ImportBatch.Status.DONE, batch.error)
        self.assertEqual(fake.call_count, 2)  # junk review R3 never reaches the LLM
        self.assertEqual(Mention.objects.filter(review__review_id="R1").count(), 2)
        self.assertTrue(Theme.objects.get(name="Grocery").emerging)
        self.assertFalse(Theme.objects.filter(name__iexact="food quality").count() > 1)
        self.assertFalse(SubTheme.objects.filter(name="Unused").exists())  # unused sub-themes are dropped
        self.assertFalse(Review.objects.filter(analyzed=False).exists())

    @WITH_KEY
    def test_unknown_theme_with_a_known_sub_theme_reuses_it(self):
        upload(self.client, SAMPLE)
        food = Theme.objects.create(name="Food Quality")
        portion = SubTheme.objects.create(theme=food, name="Portion Size")
        pipeline.save_labels(Review.objects.get(review_id="R1"),
                             [{"theme": "Food Quantity", "sub_theme": "portion size", "sentiment": "negative"}])
        self.assertFalse(Theme.objects.filter(name="Food Quantity").exists())
        self.assertEqual(Mention.objects.get().sub_theme, portion)

    @WITH_KEY
    def test_reviews_the_model_skips_are_retried_then_fail_loudly(self):
        upload(self.client, SAMPLE)
        batch = ImportBatch.objects.get()
        replies = lambda system, user, **kw: {"themes": []} if system == pipeline.DISCOVER_SYSTEM else {"results": []}
        with mock.patch("reviews.llm.complete_json", side_effect=replies):
            pipeline.run_batch(batch)
        batch.refresh_from_db()
        self.assertEqual(batch.status, ImportBatch.Status.FAILED)
        self.assertIn("could not be labelled", batch.error)


class DashboardApiTests(TestCase):
    def setUp(self):
        upload(self.client, SAMPLE)
        label("R1", ("Food Quality", "Temperature", "negative"), ("Delivery", "Rider Behaviour", "negative"))
        label("R2", ("Delivery", "Delivery Time", "positive"))
        label("R3")

    def test_theme_counts_and_filters(self):
        data = self.client.get("/api/themes").json()
        delivery = next(t for t in data["themes"] if t["name"] == "Delivery")
        self.assertEqual((delivery["reviews"], delivery["positive"], delivery["negative"]), (2, 1, 1))
        self.assertEqual(data["overview"]["no_content"], 1)
        delhi = self.client.get("/api/themes?city=Delhi").json()
        self.assertEqual([t["name"] for t in delhi["themes"]], ["Delivery"])

    def test_reviews_drill_down(self):
        theme_id = Theme.objects.get(name="Delivery").id
        data = self.client.get(f"/api/reviews?theme={theme_id}&sentiment=negative").json()
        self.assertEqual([r["review_id"] for r in data["results"]], ["R1"])
        self.assertEqual(len(data["results"][0]["labels"]), 2)

    def test_trends_compare_last_two_months(self):
        data = self.client.get("/api/trends").json()
        self.assertEqual(data["months"], ["2026-09", "2026-10"])
        self.assertEqual(data["changes"]["latest"], "2026-10")


class AskTests(TestCase):
    def setUp(self):
        upload(self.client, SAMPLE)
        label("R1", ("Delivery", "Rider Behaviour", "negative"))
        label("R2", ("Delivery", "Delivery Time", "positive"))
        label("R3")

    def test_numbers_come_from_the_database(self):
        plan = {"answerable": True, "filters": {"theme": "Delivery", "sentiment": "negative"}, "group_by": "city"}
        facts, evidence = ask.execute_plan(plan)
        self.assertEqual(facts["matching_reviews"], 1)
        self.assertEqual(facts["breakdown_by_city"], {"Pune": 1})
        self.assertEqual(evidence, ["R1"])

    @WITH_KEY
    def test_llm_wording_with_invented_numbers_is_discarded(self):
        plan = {"answerable": True, "filters": {"theme": "Delivery"}, "group_by": None}
        with mock.patch("reviews.llm.complete_json", side_effect=[plan, {"answer": "About 97 reviews."}]):
            resp = self.client.post("/api/ask", {"question": "How many delivery reviews?"}, content_type="application/json")
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.json()["answer"].startswith("2 of 3 reviews match"))
        self.assertEqual(sorted(resp.json()["evidence_review_ids"]), ["R1", "R2"])

    @WITH_KEY
    def test_unanswerable_question(self):
        with mock.patch("reviews.llm.complete_json", return_value={"answerable": False, "reason": "No revenue data."}):
            resp = self.client.post("/api/ask", {"question": "What was revenue?"}, content_type="application/json")
        self.assertIn("can't answer", resp.json()["answer"])
