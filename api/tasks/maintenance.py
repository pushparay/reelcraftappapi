"""Celery beat tasks: the reaper (no job spins forever) and retention cleanup."""
import logging
import shutil
import time
from datetime import timedelta
from pathlib import Path

from celery import shared_task
from django.conf import settings
from django.utils import timezone

from api.adapters.v1.storage import get_storage
from api.constants.enums import JobStatus
from api.helpers.v1.exceptions import ErrorCodes, RetryableError
from api.models import GenerationJob
from api.services.v1.jobs import job_state
from api.utils.v1.logging import job_log_context

logger = logging.getLogger(__name__)


@shared_task(name="api.tasks.maintenance.reap_stuck_jobs")
def reap_stuck_jobs():
    """
    Fail jobs stuck in `processing` past the hard time limit + grace (e.g. the worker was
    killed with SIGKILL / OOM and the message could not be re-delivered), so the UI never spins forever.
    Uses the longest (video) hard limit: an image job past it is certainly dead too.
    """
    limit = settings.JOB_TIME_LIMITS["video"]["hard"] + settings.JOB_REAPER_GRACE_S
    cutoff = timezone.now() - timedelta(seconds=limit)
    reaped = 0
    for job_id in GenerationJob.objects.filter(status=JobStatus.PROCESSING, started_at__lt=cutoff) \
            .values_list("id", flat=True):
        with job_log_context(job_id):
            if job_state.fail(job_id, ErrorCodes.TIMEOUT,
                              "Processing took too long and was stopped. Please try again.",
                              message="Stopped by the reaper: no progress within the time limit"):
                reaped += 1
                logger.warning("reaped stuck job")
    # Queued jobs whose message was lost (e.g. Redis flushed) are re-dispatched.
    lost_cutoff = timezone.now() - timedelta(minutes=30)
    for job in GenerationJob.objects.filter(status=JobStatus.QUEUED, updated_at__lt=lost_cutoff) \
            .select_related("asset")[:50]:
        from api.services.v1.jobs import dispatch

        with job_log_context(job.id):
            logger.warning("re-dispatching job queued for over 30 minutes")
            dispatch.enqueue(job)
    return {"reaped": reaped}


@shared_task(name="api.tasks.maintenance.cleanup_old_files")
def cleanup_old_files():
    """Delete outputs older than JOB_RETENTION_DAYS and leftover temp dirs from crashed workers."""
    storage = get_storage()
    cutoff = timezone.now() - timedelta(days=settings.JOB_RETENTION_DAYS)
    expired = 0
    for job in GenerationJob.objects.filter(created_at__lt=cutoff, expired=False).exclude(
            status__in=[JobStatus.QUEUED, JobStatus.PROCESSING]).iterator():
        try:
            storage.delete(job.output_key)
            storage.delete(job.thumbnail_key)
        except RetryableError:
            continue  # try again next run
        job.expired = True
        job.output_key = ""
        job.thumbnail_key = ""
        job.save(update_fields=["expired", "output_key", "thumbnail_key", "updated_at"])
        expired += 1

    # Source assets with no recent job are removed as well.
    from api.models import Asset

    for asset in Asset.objects.filter(created_at__lt=cutoff).exclude(storage_key="").exclude(
            jobs__created_at__gte=cutoff).iterator():
        try:
            storage.delete(asset.storage_key)
        except RetryableError:
            continue
        asset.storage_key = ""
        asset.save(update_fields=["storage_key", "updated_at"])

    temp_root = Path(settings.JOB_TEMP_DIR)
    removed = 0
    if temp_root.is_dir():
        max_age = settings.JOB_TEMP_MAX_AGE_HOURS * 3600
        for child in temp_root.iterdir():
            try:
                if time.time() - child.stat().st_mtime > max_age:
                    shutil.rmtree(child, ignore_errors=True) if child.is_dir() else child.unlink()
                    removed += 1
            except FileNotFoundError:
                continue
    logger.info("cleanup: expired %s jobs, removed %s temp entries", expired, removed)
    return {"expired_jobs": expired, "temp_removed": removed}
