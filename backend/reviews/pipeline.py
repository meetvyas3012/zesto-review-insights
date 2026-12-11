"""Theme-finding pipeline. Runs in the worker process (see management/commands/run_worker.py),
never inside a web request, because labelling hundreds of reviews takes minutes.

For one ImportBatch:
  1. discover  - show the LLM the reviews (all of them, or a large sample) and ask it to propose
                 a two-level list of themes. Nothing is hard-coded: the list comes from the data,
                 and it is extended (not replaced) when later batches bring new topics.
  2. classify  - send reviews in small batches, in parallel (sizes per provider: llm.limits()), with that list. The LLM returns
                 (theme, sub_theme, sentiment) triples per review. If a review is about something
                 the list doesn't cover, the LLM may name a new theme; we add it, marked emerging.
  3. save      - write Mentions and mark reviews analysed. A review with no mentions is NONE.
"""
import json
import logging
import random
from concurrent.futures import ThreadPoolExecutor, as_completed

from django.db import transaction
from django.utils import timezone

from . import llm
from .models import ImportBatch, Mention, Review, SubTheme, Theme

log = logging.getLogger(__name__)

SENTIMENTS = {"positive", "negative", "neutral"}

DISCOVER_SYSTEM = """You analyse customer reviews of a food-delivery app for a product manager.
Propose a two-level taxonomy of what customers talk about.

Rules:
- Themes are broad areas of the customer experience a product team owns (think: delivery,
  food, the app, support, pricing...). Use what the reviews actually discuss; do not invent
  areas nobody mentions, and do not miss a topic that several reviews raise.
- Aim for 5-12 themes. Each theme has 1-5 sub-themes that are specific and distinct.
- Prefer broad themes over narrow ones: a sub-theme should not be its own theme.
- Group by what the problem IS, not by shared words: keep "how much it costs" (prices, fees,
  discounts, value) apart from "how paying works" (payment failures, methods).
- Short, plain names (1-3 words) a PM understands at a glance. Title Case.
- Ignore filler/context ("ordered at 11 pm", "from a new place") and generic praise/complaints
  with no topic ("loved it", "worst app"): they are not themes.
- Do not create a theme for empty or meaningless reviews.
- If existing themes are given, keep them exactly (same names) and only add what is missing.

Return JSON: {"themes": [{"name": str, "description": str,
  "sub_themes": [{"name": str, "description": str}]}]}"""

CLASSIFY_SYSTEM = """You label customer reviews of a food-delivery app against a fixed taxonomy.

For each review, list every distinct topic it comments on as (theme, sub_theme, sentiment):
- A review can have several topics ("food was cold and the rider was rude" -> 2 labels).
- Label praise as well as complaints ("no bugs since the update" -> the bugs sub-theme, positive).
  Short remarks that something went RIGHT count too, even inside a negative review: "everything
  I ordered was in the bag", "no extra charge", "arrived without spilling" are positive labels.
- Check every sentence: reviews often join 2-3 unrelated remarks with "plus", "also", "but".
- sentiment is how the customer feels about THAT topic: "positive" or "negative". Read sarcasm
  correctly ("only 70 minutes, truly lightning speed" is negative). Use "neutral" only if the
  customer mentions the topic with no feeling at all (very rare).
- Ignore filler/context ("late night order", "from a new place", "ordered momos") and generic
  sign-offs ("loved it", "uninstalling", "happy customer") that carry no topic of their own.
- Reviews with no real content (".", "ok", "hmm", emoji only, keyboard mash) get an empty list.
- Use the taxonomy names exactly. Only if a topic clearly fits nowhere, invent a new short
  theme and sub_theme name (Title Case) and set "new": true on that label.

Return JSON: {"results": [{"id": str, "labels": [{"theme": str, "sub_theme": str,
  "sentiment": "positive"|"negative"|"neutral", "new": bool}]}]} with one entry per review."""


def has_content(text):
    """Cheap pre-check so obvious junk ("." "👍") never costs an LLM call."""
    return sum(ch.isalpha() for ch in text) >= 3 and len(text.split()) >= 1


def taxonomy_as_dict():
    return [
        {
            "name": t.name,
            "description": t.description,
            "sub_themes": [{"name": s.name, "description": s.description} for s in t.sub_themes.all()],
        }
        for t in Theme.objects.prefetch_related("sub_themes").order_by("id")
    ]


# ---------- step 1: discover themes ----------

def discover(reviews):
    texts = [r.text for r in reviews if has_content(r.text)]
    random.Random(0).shuffle(texts)
    budget = llm.limits()["discovery_chars"]  # ~15k tokens of text is plenty to see every topic
    sample, used = [], 0
    for t in texts:
        if used + len(t) > budget:
            break
        sample.append(t)
        used += len(t)
    existing = taxonomy_as_dict()
    user = (
        (f"Existing themes (keep these):\n{json.dumps(existing, ensure_ascii=False)}\n\n" if existing else "")
        + f"{len(sample)} reviews:\n"
        + "\n".join(f"- {t}" for t in sample)
    )
    data = llm.complete_json(DISCOVER_SYSTEM, user)
    save_taxonomy(data.get("themes", []), emerging=bool(existing))


def save_taxonomy(themes, emerging=False):
    for t in themes:
        name = clean_name(t.get("name"))
        if not name or name.upper() == "NONE":
            continue
        theme = find_theme(name)
        if theme is None:
            theme = Theme.objects.create(name=name, description=t.get("description", ""), emerging=emerging)
        for s in t.get("sub_themes", []):
            get_or_create_sub_theme(theme, s.get("name"), s.get("description", ""))


def clean_name(name):
    return " ".join(str(name or "").split())[:100]


def find_theme(name):
    return Theme.objects.filter(name__iexact=name).first()


def get_or_create_sub_theme(theme, name, description=""):
    name = clean_name(name) or "General"
    sub = theme.sub_themes.filter(name__iexact=name).first()
    return sub or SubTheme.objects.create(theme=theme, name=name, description=description)


# ---------- step 2: classify reviews ----------

def classify_chunk(chunk, taxonomy_json):
    """One LLM call for one batch of reviews. Pure function of its inputs (no DB), so it is
    safe to run in a thread."""
    user = (
        f"Taxonomy:\n{taxonomy_json}\n\nReviews:\n"
        + "\n".join(json.dumps({"id": r.review_id, "rating": r.rating, "text": r.text}, ensure_ascii=False) for r in chunk)
    )
    data = llm.complete_json(CLASSIFY_SYSTEM, user, max_tokens=4000)
    by_id = {}
    for item in data.get("results", []):
        if isinstance(item, dict) and item.get("id"):
            by_id[str(item["id"])] = item.get("labels") or []
    return by_id


def find_existing_sub_theme(theme_name, sub_name):
    """When the model names an unknown theme whose sub-theme (or the theme name itself) is already
    a sub-theme we have, e.g. "Food Quantity / Portion Size", reuse that one instead of starting
    a duplicate theme with two reviews in it."""
    if find_theme(theme_name):
        return None
    for name in (clean_name(sub_name), theme_name):
        matches = list(SubTheme.objects.filter(name__iexact=name)[:2])
        if len(matches) == 1:
            return matches[0]
    return None


@transaction.atomic
def save_labels(review, labels):
    """Store one review's labels. Unknown theme names become new (emerging) themes."""
    review.mentions.all().delete()
    for label in labels:
        if not isinstance(label, dict):
            continue
        theme_name = clean_name(label.get("theme"))
        if not theme_name or theme_name.upper() == "NONE":
            continue
        sentiment = str(label.get("sentiment", "")).lower()
        if sentiment not in SENTIMENTS:
            sentiment = "negative" if (review.rating or 3) <= 2 else "positive"
        sub = find_existing_sub_theme(theme_name, label.get("sub_theme"))
        if sub is None:
            theme = find_theme(theme_name) or Theme.objects.create(name=theme_name, emerging=True)
            sub = get_or_create_sub_theme(theme, label.get("sub_theme"))
        Mention.objects.update_or_create(review=review, sub_theme=sub, defaults={"sentiment": sentiment})
    review.analyzed = True
    review.save(update_fields=["analyzed"])


def classify(reviews):
    pending = []
    for r in reviews:
        if has_content(r.text):
            pending.append(r)
        else:
            save_labels(r, [])  # NONE without spending a call

    for attempt in range(3):  # reviews the model skipped get another try
        if not pending:
            return
        taxonomy_json = json.dumps(taxonomy_as_dict(), ensure_ascii=False)
        size, parallel = llm.limits()["batch_size"], llm.limits()["parallel_calls"]
        chunks = [pending[i : i + size] for i in range(0, len(pending), size)]
        missed = []
        with ThreadPoolExecutor(max_workers=parallel) as pool:
            futures = {pool.submit(classify_chunk, c, taxonomy_json): c for c in chunks}
            for future in as_completed(futures):
                chunk = futures[future]
                try:
                    by_id = future.result()
                except llm.LLMError as e:
                    log.warning("chunk failed: %s", e)
                    missed.extend(chunk)
                    continue
                for r in chunk:
                    if r.review_id in by_id:
                        save_labels(r, by_id[r.review_id])
                    else:
                        missed.append(r)
        pending = missed
    # Still unlabelled after 3 rounds: fail loudly rather than export a guess.
    if pending:
        raise llm.LLMError(f"{len(pending)} reviews could not be labelled, e.g. {pending[0].review_id}")


# ---------- the job ----------

def run_batch(batch):
    if not llm.active_provider():
        batch.status, batch.error = ImportBatch.Status.FAILED, "No LLM key configured"
        batch.save()
        return
    try:
        reviews = list(batch.reviews.all())
        batch.status = ImportBatch.Status.DISCOVERING
        batch.save(update_fields=["status"])
        discover(reviews)

        batch.status = ImportBatch.Status.CLASSIFYING
        batch.save(update_fields=["status"])
        classify([r for r in reviews if not r.analyzed])

        # Drop sub-themes the classifier never used, so the dashboard doesn't show empty rows.
        SubTheme.objects.filter(mentions__isnull=True).delete()
        Theme.objects.filter(sub_themes__isnull=True).delete()

        batch.status = ImportBatch.Status.DONE
    except Exception as e:  # noqa: BLE001 - surface any failure in the UI
        log.exception("batch %s failed", batch.id)
        batch.status, batch.error = ImportBatch.Status.FAILED, str(e)[:2000]
    batch.finished_at = timezone.now()
    batch.save()
