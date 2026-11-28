"""
Job state machine. The only allowed transitions:

    queued      -> processing | cancelled
    processing  -> succeeded | failed | cancelled | queued (automatic retry after a retryable error)
    failed      -> queued (user retry)

Every transition happens in one transaction with select_for_update, writes a JobEvent and
updates status/progress/stage together, so the timeline and the job row never disagree.
"""
import logging

from django.db import transaction
from django.utils import timezone

from api.constants.enums import TERMINAL_STATUSES, JobStage, JobStatus
from api.helpers.v1.exceptions import JobCancelled
from api.models import GenerationJob, JobEvent

logger = logging.getLogger(__name__)

ALLOWED_TRANSITIONS = {
    JobStatus.QUEUED: {JobStatus.PROCESSING, JobStatus.CANCELLED},
    JobStatus.PROCESSING: {JobStatus.SUCCEEDED, JobStatus.FAILED, JobStatus.CANCELLED, JobStatus.QUEUED},
    JobStatus.FAILED: {JobStatus.QUEUED},
    JobStatus.SUCCEEDED: set(),
    JobStatus.CANCELLED: set(),
}


class InvalidTransition(Exception):
    def __init__(self, current, target):
        self.current, self.target = current, target
        super().__init__(f"cannot move job from {current} to {target}")


def can_transition(current, target):
    return target in ALLOWED_TRANSITIONS.get(current, set())


def _locked(job_id):
    return GenerationJob.objects.select_for_update().get(id=job_id)


def transition(job_id, target, message="", stage=None, progress=None, **fields) -> GenerationJob:
    with transaction.atomic():
        job = _locked(job_id)
        if not can_transition(job.status, target):
            raise InvalidTransition(job.status, target)
        now = timezone.now()
        job.status = target
        if target == JobStatus.PROCESSING:
            job.started_at = now
            job.finished_at = None
        elif target == JobStatus.QUEUED:
            job.progress = 0
            job.stage = JobStage.QUEUED
            job.finished_at = None
            job.started_at = None
        elif target in TERMINAL_STATUSES:
            job.finished_at = now
        if target == JobStatus.SUCCEEDED:
            job.progress = 100
            job.stage = JobStage.DONE
            job.error_code = ""
            job.error_message = ""
        if stage is not None:
            job.stage = stage
        if progress is not None:
            job.progress = max(0, min(100, int(progress)))
        for key, value in fields.items():
            setattr(job, key, value)
        job.save()
        JobEvent.objects.create(job=job, status=target, stage=job.stage, message=message[:500])
    logger.info("job %s -> %s", job.id, target, extra={"status": target, "stage": job.stage})
    return job


def claim(job_id, task_id):
    """
    Atomically take ownership of a job for this task delivery. Returns the job, or None when
    there is nothing to do (finished, cancelled, or owned by another live delivery).

    A message re-delivered after a worker crash (acks_late + reject_on_worker_lost) carries the
    same task id, so a job stuck in `processing` with our task id is safely resumed.
    """
    with transaction.atomic():
        job = _locked(job_id)
        if job.status in TERMINAL_STATUSES:
            return None
        now = timezone.now()
        if job.status == JobStatus.QUEUED:
            if job.task_id and task_id and job.task_id != task_id:
                return None  # a newer dispatch (e.g. user retry) owns this job
            message = "Processing started" if job.attempts == 0 else f"Retry attempt {job.attempts + 1} started"
        elif job.status == JobStatus.PROCESSING and task_id and job.task_id == task_id:
            message = "Resumed after the worker restarted"
        else:
            return None
        job.status = JobStatus.PROCESSING
        job.task_id = task_id or job.task_id
        job.attempts += 1
        job.started_at = now
        job.progress = max(job.progress, 1)
        job.save()
        JobEvent.objects.create(job=job, status=job.status, stage=job.stage, message=message)
    logger.info("job claimed", extra={"status": job.status, "attempt": job.attempts})
    return job


def set_stage(job_id, stage, progress, message=""):
    """Move to a new pipeline stage (writes a JobEvent). Raises JobCancelled if no longer processing."""
    with transaction.atomic():
        job = _locked(job_id)
        if job.status != JobStatus.PROCESSING:
            raise JobCancelled()
        changed = job.stage != stage
        job.stage = stage
        job.progress = max(job.progress, min(99, int(progress)))
        job.save(update_fields=["stage", "progress", "updated_at"])
        if changed:
            JobEvent.objects.create(job=job, status=job.status, stage=stage, message=message or stage.capitalize())
    return job


def set_progress(job_id, progress):
    """Cheap progress update (no event). Raises JobCancelled when the job was cancelled meanwhile."""
    updated = GenerationJob.objects.filter(id=job_id, status=JobStatus.PROCESSING).update(
        progress=max(0, min(99, int(progress))), updated_at=timezone.now()
    )
    if not updated:
        raise JobCancelled()


def ensure_active(job_id):
    status = GenerationJob.objects.filter(id=job_id).values_list("status", flat=True).first()
    if status != JobStatus.PROCESSING:
        raise JobCancelled()


def fail(job_id, error_code, user_message, message=None):
    """Fail a job if it's still processing; a cancelled job stays cancelled."""
    try:
        return transition(
            job_id, JobStatus.FAILED, message=message or user_message,
            error_code=error_code, error_message=user_message[:500],
        )
    except InvalidTransition as exc:
        logger.info("not failing job: %s", exc)
        return None
