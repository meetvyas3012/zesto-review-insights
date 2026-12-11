"""POST /api/ask: answer a question about the reviews with numbers computed from the database.

The LLM never sees counts it could guess. It only turns the question into a small query plan
(filters + what to count). We run that plan with the ORM, and the answer text is built from
the computed numbers. The LLM may rephrase it, but a reply that contains any number we did not
compute is thrown away in favour of the plain template.
"""
import json
import re
from collections import Counter

from . import llm
from .analytics import filter_reviews, mentions_for, theme_pairs
from .models import Review, SubTheme, Theme

GROUPS = {"theme", "sub_theme", "city", "platform", "month", "rating", "sentiment"}

PLAN_SYSTEM = """You turn a product manager's question about food-delivery app reviews into a
query plan. You do NOT answer the question and you never produce numbers.

Data available per review: date (month), city, platform, star rating 1-5, text, and labels
(theme, sub_theme, sentiment positive/negative/neutral). Use only the values listed below.

Return JSON:
{"answerable": bool,            // false if the data cannot answer it (e.g. revenue, age, delivery partner names)
 "reason": str,                 // one short sentence on why not, when answerable is false
 "filters": {"theme": str|null, "sub_theme": str|null, "sentiment": str|null, "city": str|null,
             "platform": str|null, "month": "YYYY-MM"|null, "rating_min": int|null, "rating_max": int|null},
 "group_by": "theme"|"sub_theme"|"city"|"platform"|"month"|"rating"|"sentiment"|null,
 "search": str|null}            // a word that must appear in the review text, only if no label fits
Use group_by for "which/most/top/compare/trend" questions. Use theme or sub_theme filters for topics.
Words like complain/problem/issue/bad mean sentiment "negative"; praise/like/love/good mean "positive"."""

PHRASE_SYSTEM = """Write a short, direct answer (1-3 sentences) to the question using ONLY the facts
given, and include the key numbers (e.g. "Mumbai, with 21 of the 62 complaints"). Copy numbers
exactly; do not compute new ones (no new percentages or sums). Return JSON:
{"answer": str}"""


def _vocabulary():
    reviews = Review.objects.all()
    return {
        "themes": {t.name: [s.name for s in t.sub_themes.all()] for t in Theme.objects.prefetch_related("sub_themes")},
        "cities": sorted(set(reviews.values_list("city", flat=True))),
        "platforms": sorted(set(reviews.values_list("platform", flat=True))),
        "months": sorted({d.strftime("%Y-%m") for d in reviews.exclude(date__isnull=True).values_list("date", flat=True)}),
    }


def plan_question(question):
    user = f"Allowed values:\n{json.dumps(_vocabulary(), ensure_ascii=False)}\n\nQuestion: {question}"
    return llm.complete_json(PLAN_SYSTEM, user, max_tokens=1000)


def execute_plan(plan):
    """Run a plan against the database. Returns a dict of facts (all numbers computed here)."""
    f = plan.get("filters") or {}
    reviews = filter_reviews({"city": f.get("city"), "platform": f.get("platform"), "month": f.get("month")})
    if f.get("rating_min"):
        reviews = reviews.filter(rating__gte=int(f["rating_min"]))
    if f.get("rating_max"):
        reviews = reviews.filter(rating__lte=int(f["rating_max"]))
    if plan.get("search"):
        reviews = reviews.filter(text__icontains=plan["search"])
    base_count = reviews.count()

    theme = Theme.objects.filter(name__iexact=f.get("theme") or "").first()
    sub = SubTheme.objects.filter(name__iexact=f.get("sub_theme") or "").first()
    sentiment = (f.get("sentiment") or "").lower() or None

    # Each matching (review, theme or sub-theme) pair, with the facts we may group by.
    rows = []
    topic_filter = theme or sub or sentiment
    use_sub = bool(sub) or plan.get("group_by") == "sub_theme"
    if topic_filter or plan.get("group_by") in {"theme", "sub_theme", "sentiment"}:
        mentions = list(mentions_for(reviews))
        if use_sub:
            items = [(m.review, m.sub_theme, m.sentiment) for m in mentions]
        else:
            by_pk = {m.review_id: m.review for m in mentions}
            items = [(by_pk[r_pk], s_obj, s) for (r_pk, _), (s, s_obj) in theme_pairs(mentions).items()]
        for review, s_obj, s in items:
            if theme and s_obj.theme_id != theme.id:
                continue
            if sub and s_obj.id != sub.id:
                continue
            if sentiment and s != sentiment:
                continue
            rows.append({"review": review, "theme": s_obj.theme.name, "sub_theme": s_obj.name, "sentiment": s})
    else:
        rows = [{"review": r} for r in reviews]

    matching_ids = sorted({row["review"].review_id for row in rows})
    facts = {
        "matching_reviews": len(matching_ids),
        "out_of_reviews": base_count,
        "filters_used": {k: v for k, v in {**f, "search": plan.get("search")}.items() if v},
    }
    if base_count:
        facts["share_percent"] = round(100 * len(matching_ids) / base_count, 1)

    group_by = plan.get("group_by")
    if group_by in GROUPS:
        counts = Counter()
        seen = set()
        for row in rows:
            r = row["review"]
            key = {
                "theme": row.get("theme"), "sub_theme": row.get("sub_theme"), "sentiment": row.get("sentiment"),
                "city": r.city, "platform": r.platform, "rating": r.rating,
                "month": r.date.strftime("%Y-%m") if r.date else None,
            }[group_by]
            if key is not None and (r.pk, key) not in seen:  # count each review once per group
                seen.add((r.pk, key))
                counts[str(key)] += 1
        facts["breakdown_by_" + group_by] = dict(counts.most_common(10))

    evidence = sorted(rows, key=lambda row: (row["review"].rating or 3, row["review"].review_id))
    evidence_ids = list(dict.fromkeys(row["review"].review_id for row in evidence))[:8]
    return facts, evidence_ids


def template_answer(facts):
    filters = ", ".join(f"{k}={v}" for k, v in facts["filters_used"].items()) or "all reviews"
    text = f"{facts['matching_reviews']} of {facts['out_of_reviews']} reviews match ({filters})."
    for key, value in facts.items():
        if key.startswith("breakdown_by_") and value:
            parts = ", ".join(f"{k}: {v}" for k, v in value.items())
            text += f" By {key.removeprefix('breakdown_by_').replace('_', ' ')}: {parts}."
    return text


def _numbers(text):
    return set(re.findall(r"\d+(?:\.\d+)?", text))


def answer(question):
    plan = plan_question(question)
    if not plan.get("answerable", True):
        return {"answer": "The review data can't answer that. " + (plan.get("reason") or ""),
                "evidence_review_ids": [], "facts": None}
    facts, evidence_ids = execute_plan(plan)
    text = template_answer(facts)
    try:
        phrased = llm.complete_json(
            PHRASE_SYSTEM, f"Question: {question}\nFacts: {json.dumps(facts, ensure_ascii=False)}", max_tokens=400
        ).get("answer", "")
        allowed = _numbers(json.dumps(facts)) | _numbers(question)
        if phrased and _numbers(phrased) <= allowed:
            text = phrased
    except llm.LLMError:
        pass
    return {"answer": text, "evidence_review_ids": evidence_ids, "facts": facts}
