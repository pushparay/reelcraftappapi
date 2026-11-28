import logging

from django.conf import settings
from django.db import IntegrityError, transaction

from api.adapters.v1.storage import get_storage
from api.constants.enums import ACTIVE_STATUSES, AssetStatus, JobStatus
from api.helpers.v1.exceptions import (
    ConflictException,
    ErrorCodes,
    ForbiddenException,
    NotFoundException,
    TooManyRequestsException,
    ValidationException,
)
from api.models import GenerationJob, JobEvent
from api.services.v1.assets.asset_service import AssetService
from api.services.v1.common import features
from api.services.v1.jobs import dispatch, job_state
from api.services.v1.platforms.formats_service import FormatsService

logger = logging.getLogger(__name__)

KIND_LABELS = {"image": "an image", "video": "a video", "url": "a product URL"}


def format_compatibility(fmt, asset):
    """Return None when the asset can be rendered into fmt, otherwise a user-facing reason."""
    kind = asset.input_kind
    if kind not in fmt.allowed_input_kinds:
        needed = " or ".join(KIND_LABELS[k] for k in fmt.allowed_input_kinds)
        return f"{fmt.name} needs {needed} as input."
    return None


class JobService:
    @staticmethod
    def get_for_client(client_id, job_id, with_related=True) -> GenerationJob:
        qs = GenerationJob.objects.filter(id=job_id, client_id=client_id)
        if with_related:
            qs = qs.select_related("asset").prefetch_related("events")
        job = qs.first()
        if not job:
            raise NotFoundException("Job not found.")
        return job

    @classmethod
    def create(cls, client_id, req, idempotency_key=None):
        """Returns (job, created)."""
        if idempotency_key:
            existing = GenerationJob.objects.filter(client_id=client_id, idempotency_key=idempotency_key).first()
            if existing:
                cls._assert_same_request(existing, req)
                return existing, False

        asset = AssetService.get_for_client(client_id, req.asset_id)
        if asset.status != AssetStatus.READY:
            raise ConflictException("The upload isn't finished yet.", error_code="ASSET_NOT_READY")

        fmt = FormatsService.get_format(req.platform, req.format_key)
        if not fmt:
            raise ValidationException("Unknown format for this platform.", error_code="UNKNOWN_FORMAT")
        reason = format_compatibility(fmt, asset)
        if reason:
            raise ValidationException(reason, error_code=ErrorCodes.FORMAT_MISMATCH)

        active = GenerationJob.objects.filter(client_id=client_id, status__in=list(ACTIVE_STATUSES)).count()
        if active >= settings.MAX_CONCURRENT_JOBS_PER_CLIENT:
            raise TooManyRequestsException(
                f"You already have {active} jobs running. Wait for one to finish.",
                error_code="TOO_MANY_ACTIVE_JOBS",
            )

        try:
            with transaction.atomic():
                job = GenerationJob.objects.create(
                    client_id=client_id,
                    asset=asset,
                    platform=req.platform,
                    format_key=req.format_key,
                    options=req.options.dict(),
                    status=JobStatus.QUEUED,
                    stage="queued",
                    idempotency_key=idempotency_key,
                )
                JobEvent.objects.create(job=job, status=JobStatus.QUEUED, stage="queued", message="Job created")
                dispatch.enqueue(job)
        except IntegrityError:
            # Two concurrent requests with the same Idempotency-Key: the other one won.
            existing = GenerationJob.objects.filter(client_id=client_id, idempotency_key=idempotency_key).first()
            if not existing:
                raise
            return existing, False
        return job, True

    @staticmethod
    def _assert_same_request(job, req):
        if (str(job.asset_id), job.platform, job.format_key) != (str(req.asset_id), req.platform, req.format_key):
            raise ConflictException("Idempotency-Key was already used for a different request.",
                                    error_code="IDEMPOTENCY_KEY_REUSED")

    @staticmethod
    def list_for_client(client_id, query):
        qs = GenerationJob.objects.filter(client_id=client_id).select_related("asset").order_by("-created_at")
        if query.status:
            qs = qs.filter(status=query.status)
        total = qs.count()
        start = (query.page - 1) * query.page_size
        items = list(qs[start:start + query.page_size])
        meta = {
            "page": query.page,
            "page_size": query.page_size,
            "total": total,
            "total_pages": (total + query.page_size - 1) // query.page_size,
        }
        return items, meta

    @classmethod
    def retry(cls, client_id, job_id):
        job = cls.get_for_client(client_id, job_id, with_related=False)
        if job.status != JobStatus.FAILED:
            raise ConflictException("Only failed jobs can be retried.", error_code="NOT_RETRYABLE")
        with transaction.atomic():
            job = job_state.transition(job.id, JobStatus.QUEUED, message="Retry requested",
                                       error_code="", error_message="", attempts=0)
            dispatch.enqueue(job)
        return cls.get_for_client(client_id, job_id)

    @classmethod
    def cancel(cls, client_id, job_id):
        job = cls.get_for_client(client_id, job_id, with_related=False)
        try:
            job_state.transition(job.id, JobStatus.CANCELLED, message="Cancelled by user")
        except job_state.InvalidTransition:
            raise ConflictException("This job has already finished.", error_code="NOT_CANCELLABLE")
        return cls.get_for_client(client_id, job_id)

    @classmethod
    def delete(cls, client_id, job_id):
        """Delete a finished job and its files. Running jobs must be cancelled first."""
        job = cls.get_for_client(client_id, job_id, with_related=False)
        if job.status in ACTIVE_STATUSES:
            raise ConflictException("Cancel the job before deleting it.", error_code="JOB_ACTIVE")
        storage = get_storage()
        for key in (job.output_key, job.thumbnail_key):
            storage.delete(key)  # RetryableError -> 503, nothing deleted from the DB yet
        job.delete()

    @classmethod
    def regenerate_copy(cls, client_id, job_id, tone=None):
        from api.services.v1.copy.copy_service import CopyService

        if not features.ai_copy_enabled():
            raise ForbiddenException("AI captions are turned off on this server.", error_code="FEATURE_DISABLED")
        job = cls.get_for_client(client_id, job_id)
        if job.status != JobStatus.SUCCEEDED:
            raise ConflictException("Copy can be regenerated once the job has finished.", error_code="NOT_READY")
        if tone:
            job.options = {**job.options, "tone": tone}
            job.save(update_fields=["options", "updated_at"])
        CopyService.regenerate(job)
        return cls.get_for_client(client_id, job_id)

    # --- serialisation helpers -------------------------------------------------------
    @staticmethod
    def signed_urls(job):
        """(output_url, download_url, thumbnail_url); each None when not available. Links expire."""
        if job.expired:
            return None, None, None
        storage = get_storage()
        expiry = settings.PRESIGNED_DOWNLOAD_EXPIRY_S
        thumb = storage.create_download_url(job.thumbnail_key, expiry) if job.thumbnail_key else None
        if job.status != JobStatus.SUCCEEDED or not job.output_key:
            return None, None, thumb
        ext = job.output_key.rsplit(".", 1)[-1]
        download_name = f"reelcraft-{job.platform}-{job.format_key}-{str(job.id)[:8]}.{ext}"
        output = storage.create_download_url(job.output_key, expiry)
        download = storage.create_download_url(job.output_key, expiry, download_name=download_name)
        return output, download, thumb
