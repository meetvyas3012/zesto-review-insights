"""Read-side helpers shared by the dashboard endpoints, the label export and /api/ask.

The counting unit everywhere is a (review, theme) pair: "how many reviews talk about Delivery,
and how did each of them feel about it". When one review has two sub-themes of the same theme
with different feelings, negative wins for the theme (a complaint is what Priya needs to see).
"""
from collections import defaultdict
from datetime import date

from django.db.models import Avg, Count

from .models import Mention, Review

SENTIMENT_RANK = {"negative": 0, "positive": 1, "neutral": 2}


def month_bounds(month):
    """'2026-09' -> (date(2026,9,1), date(2026,10,1)); None if malformed."""
    try:
        y, m = (int(x) for x in month.split("-")[:2])
        start = date(y, m, 1)
    except (ValueError, AttributeError):
        return None
    end = date(y + (m == 12), m % 12 + 1, 1)
    return start, end


def filter_reviews(params, qs=None):
    """Apply the dashboard filters (city, platform, month, rating) to a Review queryset."""
    qs = qs if qs is not None else Review.objects.all()
    if params.get("city"):
        qs = qs.filter(city__iexact=params["city"])
    if params.get("platform"):
        qs = qs.filter(platform__iexact=params["platform"])
    if params.get("month"):
        bounds = month_bounds(params["month"])
        if bounds:
            qs = qs.filter(date__gte=bounds[0], date__lt=bounds[1])
    if params.get("rating"):
        try:
            qs = qs.filter(rating=int(params["rating"]))
        except ValueError:
            pass
    return qs


def mentions_for(reviews_qs):
    return Mention.objects.filter(review__in=reviews_qs).select_related("sub_theme__theme", "review")


def theme_pairs(mentions):
    """{(review_pk, theme_id): (sentiment, sub_theme)} using the 'negative wins' rule."""
    pairs = {}
    for m in mentions:
        key = (m.review_id, m.sub_theme.theme_id)
        if key not in pairs or SENTIMENT_RANK[m.sentiment] < SENTIMENT_RANK[pairs[key][0]]:
            pairs[key] = (m.sentiment, m.sub_theme)
    return pairs


def _empty_counts():
    return {"reviews": 0, "positive": 0, "negative": 0, "neutral": 0}


def theme_summary(reviews_qs):
    """Themes with sub-themes, each with review counts and the sentiment split."""
    mentions = list(mentions_for(reviews_qs))
    themes = {}
    for (_, theme_id), (sentiment, sub) in theme_pairs(mentions).items():
        t = themes.setdefault(theme_id, {"id": theme_id, "name": sub.theme.name, "emerging": sub.theme.emerging,
                                         **_empty_counts(), "sub_themes": {}})
        t["reviews"] += 1
        t[sentiment] += 1
    for m in mentions:  # sub-theme counts are per (review, sub-theme)
        s = themes[m.sub_theme.theme_id]["sub_themes"].setdefault(
            m.sub_theme_id, {"id": m.sub_theme_id, "name": m.sub_theme.name, **_empty_counts()})
        s["reviews"] += 1
        s[m.sentiment] += 1
    result = []
    for t in themes.values():
        t["sub_themes"] = sorted(t["sub_themes"].values(), key=lambda s: (-s["negative"], -s["reviews"]))
        result.append(t)
    return sorted(result, key=lambda t: (-t["negative"], -t["reviews"]))


def overview(reviews_qs):
    analysed = reviews_qs.filter(analyzed=True)
    with_topics = analysed.filter(mentions__isnull=False).distinct()
    stats = reviews_qs.aggregate(total=Count("id"), avg_rating=Avg("rating"))
    return {
        "reviews": stats["total"],
        "avg_rating": round(stats["avg_rating"], 2) if stats["avg_rating"] is not None else None,
        "analysed": analysed.count(),
        "no_content": analysed.count() - with_topics.count(),
    }


def monthly_trends(reviews_qs):
    """Per theme and month: reviews, negative count. Plus the biggest movers between the last
    two months (by share of reviews that complain about the theme)."""
    mentions = list(mentions_for(reviews_qs.exclude(date__isnull=True)))
    review_months = {r.id: r.date.strftime("%Y-%m") for r in reviews_qs.exclude(date__isnull=True).only("id", "date")}
    months = sorted(set(review_months.values()))
    totals = defaultdict(int)
    for month in review_months.values():
        totals[month] += 1

    series = {}
    for (review_pk, theme_id), (sentiment, sub) in theme_pairs(mentions).items():
        month = review_months[review_pk]
        t = series.setdefault(theme_id, {"id": theme_id, "name": sub.theme.name,
                                         "months": {m: {"reviews": 0, "negative": 0} for m in months}})
        t["months"][month]["reviews"] += 1
        t["months"][month]["negative"] += sentiment == "negative"

    changes = []
    if len(months) >= 2:
        prev, last = months[-2], months[-1]
        for t in series.values():
            a, b = t["months"][prev], t["months"][last]
            share_prev = a["negative"] / totals[prev] if totals[prev] else 0
            share_last = b["negative"] / totals[last] if totals[last] else 0
            changes.append({
                "theme_id": t["id"], "theme": t["name"],
                "negative_prev": a["negative"], "negative_last": b["negative"],
                "share_prev": round(share_prev, 3), "share_last": round(share_last, 3),
                "delta": round(share_last - share_prev, 3),
            })
        changes.sort(key=lambda c: -abs(c["delta"]))

    return {
        "months": months,
        "reviews_per_month": [totals[m] for m in months],
        "themes": [{"id": t["id"], "name": t["name"], "months": [t["months"][m] for m in months]}
                   for t in sorted(series.values(), key=lambda t: t["name"])],
        "changes": {"previous": months[-2] if len(months) >= 2 else None,
                    "latest": months[-1] if months else None,
                    "items": changes},
    }


def export_rows():
    """One row per (review, theme); reviews with no themes get NONE."""
    reviews = list(Review.objects.order_by("review_id"))
    pairs = theme_pairs(Mention.objects.select_related("sub_theme__theme"))
    by_review = defaultdict(list)
    for (review_pk, _), (sentiment, sub) in pairs.items():
        by_review[review_pk].append((sub.theme.name, sub.name, sentiment))
    for r in reviews:
        rows = sorted(by_review.get(r.id, [])) or [("NONE", "NONE", "neutral")]
        for theme, sub, sentiment in rows:
            yield r.review_id, theme, sub, sentiment
