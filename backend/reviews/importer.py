"""CSV import: validate, store reviews, and queue an ImportBatch for the worker."""
import csv
import io
from datetime import date

from django.db import transaction

from .models import ImportBatch, Review

REQUIRED_COLUMNS = {"review_id", "date", "city", "platform", "rating", "review_text"}
MAX_ROWS = 5000


class ImportErrorWithMessage(Exception):
    pass


def _parse_date(value):
    try:
        return date.fromisoformat(value.strip()[:10])
    except ValueError:
        return None


def _parse_rating(value):
    try:
        rating = int(float(value))
    except (TypeError, ValueError):
        return None
    return rating if 1 <= rating <= 5 else None


def import_csv(uploaded_file, filename=""):
    """Returns (batch, created_count, skipped_ids). Raises ImportErrorWithMessage on bad input."""
    try:
        text = uploaded_file.read().decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ImportErrorWithMessage("The file is not UTF-8 text.")
    reader = csv.DictReader(io.StringIO(text))
    columns = {(c or "").strip().lower() for c in (reader.fieldnames or [])}
    missing = REQUIRED_COLUMNS - columns
    if missing:
        raise ImportErrorWithMessage(f"Missing column(s): {', '.join(sorted(missing))}")

    rows = [{(k or "").strip().lower(): (v or "").strip() for k, v in row.items()} for row in reader]
    if not rows:
        raise ImportErrorWithMessage("The file has no rows.")
    if len(rows) > MAX_ROWS:
        raise ImportErrorWithMessage(f"Too many rows ({len(rows)}); the limit is {MAX_ROWS}.")

    existing = set(Review.objects.filter(review_id__in=[r["review_id"] for r in rows]).values_list("review_id", flat=True))
    skipped, seen, new = [], set(), []
    for row in rows:
        rid = row["review_id"]
        if not rid or rid in existing or rid in seen:
            skipped.append(rid)
            continue
        seen.add(rid)
        new.append(row)

    with transaction.atomic():
        batch = ImportBatch.objects.create(filename=filename[:255], total=len(new))
        Review.objects.bulk_create(
            Review(
                review_id=row["review_id"][:64],
                batch=batch,
                date=_parse_date(row["date"]),
                city=row["city"][:100],
                platform=row["platform"].lower()[:50],
                rating=_parse_rating(row["rating"]),
                text=row["review_text"],
            )
            for row in new
        )
        if not new:  # nothing to do: don't leave an empty job in the queue
            batch.status = ImportBatch.Status.DONE
            batch.save(update_fields=["status"])
    return batch, len(new), skipped
