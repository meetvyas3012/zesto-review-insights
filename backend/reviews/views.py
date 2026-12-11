"""HTTP API. Views stay thin: validation and shaping only; the work lives in importer.py,
analytics.py, pipeline.py (worker) and ask.py."""
import csv

from django.core.paginator import Paginator
from django.db import connection
from django.db.models import Count, Prefetch, Q
from django.http import HttpResponse
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.response import Response

from . import analytics, ask as ask_service, llm
from .importer import ImportErrorWithMessage, import_csv
from .models import ImportBatch, Mention, Review

IN_PROGRESS = [ImportBatch.Status.PENDING, ImportBatch.Status.DISCOVERING, ImportBatch.Status.CLASSIFYING]


@api_view(["GET"])
def health(request):
    connection.ensure_connection()
    return Response({"status": "ok", "llm_configured": llm.active_provider() is not None})


def _status_payload():
    latest = ImportBatch.objects.first()
    batch = None
    if latest:
        analysed = latest.reviews.filter(analyzed=True).count()
        batch = {"id": latest.id, "filename": latest.filename, "status": latest.status, "error": latest.error,
                 "total": latest.total, "analysed": analysed, "created_at": latest.created_at}
    return {
        "llm": llm.describe(),
        "reviews": Review.objects.count(),
        "unanalysed": Review.objects.filter(analyzed=False).count(),
        "processing": ImportBatch.objects.filter(status__in=IN_PROGRESS).exists(),
        "batch": batch,
    }


@api_view(["GET"])
def status(request):
    return Response(_status_payload())


@api_view(["POST"])
@parser_classes([MultiPartParser, FormParser])
def import_reviews(request):
    upload = request.FILES.get("file")
    if upload is None:
        return Response({"error": "Upload the CSV in a form field named 'file'."}, status=400)
    try:
        batch, created, skipped = import_csv(upload, upload.name)
    except ImportErrorWithMessage as e:
        return Response({"error": str(e)}, status=400)
    return Response(
        {"batch_id": batch.id, "imported": created, "skipped_duplicates": len(skipped),
         "llm_configured": llm.active_provider() is not None},
        status=202,
    )


@api_view(["POST"])
def retry_batch(request, batch_id):
    updated = ImportBatch.objects.filter(id=batch_id, status=ImportBatch.Status.FAILED).update(
        status=ImportBatch.Status.PENDING, error="")
    if not updated:
        return Response({"error": "Only a failed batch can be retried."}, status=400)
    return Response({"status": "pending"}, status=202)


@api_view(["GET"])
def export_labels(request):
    """202 while themes are being worked out, 503 if they can't be (no key / failed), else CSV."""
    s = _status_payload()
    if s["unanalysed"]:
        if not s["llm"]["configured"]:
            return Response({"status": "waiting", "error": "No LLM key configured."}, status=503)
        if s["batch"] and s["batch"]["status"] == ImportBatch.Status.FAILED and not s["processing"]:
            return Response({"status": "failed", "error": s["batch"]["error"]}, status=503)
        return Response({"status": "processing", "analysed": s["reviews"] - s["unanalysed"],
                         "total": s["reviews"]}, status=202)
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = 'attachment; filename="labels.csv"'
    writer = csv.writer(response)
    writer.writerow(["review_id", "theme", "sub_theme", "sentiment"])
    writer.writerows(analytics.export_rows())
    return response


@api_view(["GET"])
def filter_options(request):
    reviews = Review.objects.all()
    return Response({
        "cities": sorted(set(reviews.exclude(city="").values_list("city", flat=True))),
        "platforms": sorted(set(reviews.exclude(platform="").values_list("platform", flat=True))),
        "months": sorted({d.strftime("%Y-%m") for d in reviews.exclude(date__isnull=True).values_list("date", flat=True)}),
        "ratings": [1, 2, 3, 4, 5],
    })


@api_view(["GET"])
def themes(request):
    reviews = analytics.filter_reviews(request.query_params)
    return Response({"overview": analytics.overview(reviews), "themes": analytics.theme_summary(reviews)})


@api_view(["GET"])
def trends(request):
    # The month filter would hide the trend itself, so it is ignored here.
    params = {k: v for k, v in request.query_params.items() if k != "month"}
    return Response(analytics.monthly_trends(analytics.filter_reviews(params)))


@api_view(["GET"])
def review_list(request):
    """Reviews behind a number: filter by theme / sub_theme / sentiment / none plus the
    dashboard filters and a text search. Paginated."""
    p = request.query_params
    reviews = analytics.filter_reviews(p)
    topic = Q()
    if p.get("theme"):
        topic &= Q(sub_theme__theme_id=p["theme"])
    if p.get("sub_theme"):
        topic &= Q(sub_theme_id=p["sub_theme"])
    if p.get("theme") or p.get("sub_theme") or p.get("sentiment"):
        if p.get("sentiment"):
            topic &= Q(sentiment=p["sentiment"])
        reviews = reviews.filter(id__in=Mention.objects.filter(topic).values("review_id"))
    if p.get("none") == "1":
        reviews = reviews.filter(analyzed=True).annotate(n=Count("mentions")).filter(n=0)
    if p.get("q"):
        reviews = reviews.filter(text__icontains=p["q"])
    if p.get("ids"):  # e.g. the evidence behind an /api/ask answer
        reviews = reviews.filter(review_id__in=p["ids"].split(","))
    reviews = reviews.prefetch_related(
        Prefetch("mentions", queryset=Mention.objects.select_related("sub_theme__theme")))
    page = Paginator(reviews.order_by("-date", "review_id"), 25).get_page(p.get("page", 1))
    return Response({
        "count": page.paginator.count,
        "page": page.number,
        "pages": page.paginator.num_pages,
        "results": [
            {"review_id": r.review_id, "date": r.date, "city": r.city, "platform": r.platform,
             "rating": r.rating, "text": r.text, "analysed": r.analyzed,
             "labels": [{"theme": m.sub_theme.theme.name, "theme_id": m.sub_theme.theme_id,
                         "sub_theme": m.sub_theme.name, "sentiment": m.sentiment} for m in r.mentions.all()]}
            for r in page.object_list
        ],
    })


@api_view(["POST"])
@parser_classes([JSONParser])
def ask(request):
    question = str((request.data or {}).get("question", "")).strip()
    if not question:
        return Response({"error": "Send {\"question\": \"...\"}"}, status=400)
    if not llm.active_provider():
        return Response({"answer": "No LLM key is configured, so questions can't be answered yet.",
                         "evidence_review_ids": []}, status=503)
    try:
        return Response(ask_service.answer(question[:500]))
    except llm.LLMError as e:
        return Response({"answer": f"The LLM call failed: {e}", "evidence_review_ids": []}, status=502)
