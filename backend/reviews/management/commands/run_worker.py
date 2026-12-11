"""Background worker: picks up imported batches and runs the theme pipeline on them.

Runs as its own container (see docker-compose.yml), so slow LLM calls never block the API
and a code reload of the web server never kills a half-finished job.
"""
import logging
import time

from django.core.management.base import BaseCommand
from django.db import close_old_connections

from reviews import llm
from reviews.models import ImportBatch
from reviews.pipeline import run_batch

log = logging.getLogger(__name__)


class Command(BaseCommand):
    help = "Process imported review batches in the background."

    def handle(self, *args, **options):
        logging.basicConfig(level=logging.INFO, format="%(asctime)s worker %(levelname)s %(message)s")
        # A batch left half-done by a previous run (container restarted) starts again.
        ImportBatch.objects.filter(
            status__in=[ImportBatch.Status.DISCOVERING, ImportBatch.Status.CLASSIFYING]
        ).update(status=ImportBatch.Status.PENDING)
        log.info("worker started, LLM: %s", llm.describe())
        while True:
            close_old_connections()
            batch = ImportBatch.objects.filter(status=ImportBatch.Status.PENDING).order_by("created_at").first()
            if batch and llm.active_provider():
                log.info("processing batch %s (%s reviews)", batch.id, batch.total)
                run_batch(batch)
                log.info("batch %s finished: %s %s", batch.id, batch.status, batch.error)
            else:
                time.sleep(2)
