"""
process_job: idempotent, safe under re-delivery (acks_late + reject_on_worker_lost).

1. claim the job atomically (skip if finished/cancelled/owned by another dispatch)
2. run the pipeline
3. map the error taxonomy onto job state:
   RetryableError  -> back to queued + Celery retry with exponential backoff + jitter (max attempts)
   PermanentError  -> failed immediately with a friendly error_code/message
   JobCancelled    -> stop quietly
   SoftTimeLimit   -> failed (TIMEOUT); ffmpeg is killed by the pipeline's finally blocks
   anything else   -> failed with a generic message; traceback to logs only
"""
import logging
import random
import time

from celery import shared_task
from celery.exceptions import SoftTimeLimitExceeded
from django.conf import settings

from api.constants.enums import JobStatus
from api.helpers.v1.exceptions import ErrorCodes, JobCancelled, PermanentError, RetryableError
from api.models import GenerationJob
from api.services.v1.jobs import job_state
from api.services.v1.jobs.pipeline import run_pipeline
from api.utils.v1.logging import job_log_context

logger = logging.getLogger(__name__)

GENERIC_MESSAGE = "Something went wrong while processing your content. Please try again."


def backoff_seconds(attempt: int, base: float = 5.0, cap: float = 120.0) -> int:
    """Exponential backoff with full jitter: attempt 1 -> ~2.5-7.5s, 2 -> ~5-15s, ..."""
    delay = min(cap, base * (2 ** (attempt - 1)))
    return max(1, int(delay * random.uniform(0.5, 1.5)))


@shared_task(bind=True, name="api.tasks.jobs.process_job", acks_late=True, max_retries=None)
def process_job(self, job_id):
    with job_log_context(job_id):
        try:
            job = job_state.claim(job_id, self.request.id)
        except GenerationJob.DoesNotExist:
            logger.warning("job not found; dropping task")
            return {"skipped": "missing"}
        if job is None:
            logger.info("nothing to do (finished, cancelled or owned elsewhere)")
            return {"skipped": True}

        try:
            run_pipeline(job)
            return {"status": JobStatus.SUCCEEDED}
        except JobCancelled:
            logger.info("job cancelled during processing")
            return {"status": JobStatus.CANCELLED}
        except SoftTimeLimitExceeded:
            job_state.fail(job_id, ErrorCodes.TIMEOUT, "Processing took too long. Try a shorter or smaller file.")
            return {"status": JobStatus.FAILED}
        except RetryableError as exc:
            if job.attempts < settings.JOB_MAX_ATTEMPTS:
                countdown = backoff_seconds(job.attempts)
                logger.warning("retryable error %s; retrying in %ss", exc.error_code, countdown,
                               extra={"error_code": exc.error_code, "attempt": job.attempts})
                try:
                    job_state.transition(
                        job_id, JobStatus.QUEUED,
                        message=f"{exc.user_message} Retrying in {countdown}s "
                                f"(attempt {job.attempts + 1} of {settings.JOB_MAX_ATTEMPTS}).",
                    )
                except job_state.InvalidTransition:
                    return {"status": "cancelled"}
                if self.request.is_eager:
                    # Eager/thread mode (tests, dev without Redis): Celery doesn't re-run eager
                    # retries, so run the next attempt inline after a capped sleep.
                    time.sleep(min(countdown, settings.EAGER_RETRY_MAX_SLEEP_S))
                    return process_job.apply(args=[job_id], task_id=self.request.id).get()
                raise self.retry(countdown=countdown, exc=exc)
            logger.error("retryable error on final attempt: %s", exc, extra={"error_code": exc.error_code})
            job_state.fail(job_id, exc.error_code, exc.user_message)
            return {"status": JobStatus.FAILED}
        except PermanentError as exc:
            logger.warning("permanent error: %s", exc, extra={"error_code": exc.error_code})
            job_state.fail(job_id, exc.error_code, exc.user_message)
            return {"status": JobStatus.FAILED}
        except Exception:
            logger.exception("unexpected error while processing job")
            job_state.fail(job_id, ErrorCodes.UNKNOWN, GENERIC_MESSAGE)
            return {"status": JobStatus.FAILED}
