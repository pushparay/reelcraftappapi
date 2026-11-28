"""State machine, task idempotency, retry vs permanent errors, reaper and cleanup."""
from datetime import timedelta
from unittest import mock

import pytest
from django.utils import timezone

from api.constants.enums import AssetKind, AssetStatus, JobStatus
from api.helpers.v1.exceptions import PermanentError, RetryableError
from api.models import Asset, GenerationJob, JobEvent
from api.services.v1.jobs import job_state
from api.tasks.jobs import backoff_seconds, process_job
from api.tasks.maintenance import cleanup_old_files, reap_stuck_jobs
from api.tests.conftest import CLIENT_A

pytestmark = pytest.mark.django_db


@pytest.fixture
def job():
    asset = Asset.objects.create(client_id=CLIENT_A, kind=AssetKind.IMAGE, status=AssetStatus.READY,
                                 mime_type="image/png", storage_key="uploads/x/source.png")
    return GenerationJob.objects.create(client_id=CLIENT_A, asset=asset, platform="instagram",
                                        format_key="feed_square", task_id="task-1")


# --- state machine ---------------------------------------------------------------------
@pytest.mark.parametrize("path", [
    [JobStatus.PROCESSING, JobStatus.SUCCEEDED],
    [JobStatus.PROCESSING, JobStatus.FAILED, JobStatus.QUEUED, JobStatus.PROCESSING],
    [JobStatus.CANCELLED],
    [JobStatus.PROCESSING, JobStatus.CANCELLED],
    [JobStatus.PROCESSING, JobStatus.QUEUED],
])
def test_allowed_transitions(job, path):
    for target in path:
        job_state.transition(job.id, target, message=f"to {target}")
    job.refresh_from_db()
    assert job.status == path[-1]
    assert JobEvent.objects.filter(job=job).count() == len(path)


@pytest.mark.parametrize("path", [
    [JobStatus.SUCCEEDED],                                   # must go through processing
    [JobStatus.FAILED],
    [JobStatus.PROCESSING, JobStatus.SUCCEEDED, JobStatus.QUEUED],
    [JobStatus.CANCELLED, JobStatus.QUEUED],
])
def test_forbidden_transitions(job, path):
    with pytest.raises(job_state.InvalidTransition):
        for target in path:
            job_state.transition(job.id, target)


def test_terminal_transition_sets_finished_and_progress(job):
    job_state.transition(job.id, JobStatus.PROCESSING)
    done = job_state.transition(job.id, JobStatus.SUCCEEDED)
    assert done.progress == 100 and done.stage == "done" and done.finished_at is not None


# --- claim / idempotent re-delivery ------------------------------------------------------
def test_claim_is_idempotent_and_supports_redelivery(job):
    claimed = job_state.claim(job.id, "task-1")
    assert claimed.status == JobStatus.PROCESSING and claimed.attempts == 1
    # A different delivery must not steal it...
    assert job_state.claim(job.id, "task-other") is None
    # ...but the same message re-delivered after a worker crash resumes it.
    resumed = job_state.claim(job.id, "task-1")
    assert resumed is not None and resumed.attempts == 2
    assert JobEvent.objects.filter(job=job, message__startswith="Resumed").exists()


def test_stale_dispatch_is_ignored(job):
    assert job_state.claim(job.id, "old-task") is None  # job.task_id is task-1


def test_finished_job_is_skipped_on_redelivery(job):
    job_state.transition(job.id, JobStatus.PROCESSING)
    job_state.transition(job.id, JobStatus.SUCCEEDED)
    with mock.patch("api.tasks.jobs.run_pipeline") as pipeline:
        result = process_job.apply(args=[str(job.id)], task_id="task-1").get()
    assert result == {"skipped": True}
    pipeline.assert_not_called()


def test_cancelled_job_is_never_processed(job):
    job_state.transition(job.id, JobStatus.CANCELLED)
    with mock.patch("api.tasks.jobs.run_pipeline") as pipeline:
        process_job.apply(args=[str(job.id)], task_id="task-1")
    pipeline.assert_not_called()


# --- error taxonomy ----------------------------------------------------------------------
def test_permanent_error_fails_immediately(job):
    with mock.patch("api.tasks.jobs.run_pipeline", side_effect=PermanentError("Bad file", error_code="CORRUPT_MEDIA")):
        process_job.apply(args=[str(job.id)], task_id="task-1")
    job.refresh_from_db()
    assert (job.status, job.error_code, job.error_message, job.attempts) == ("failed", "CORRUPT_MEDIA", "Bad file", 1)


def test_retryable_error_retries_then_succeeds(job):
    calls = {"n": 0}

    def flaky(j):
        calls["n"] += 1
        if calls["n"] < 3:
            raise RetryableError("Network blip")
        job_state.transition(j.id, JobStatus.SUCCEEDED)

    with mock.patch("api.tasks.jobs.run_pipeline", side_effect=flaky), \
            mock.patch("api.tasks.jobs.backoff_seconds", return_value=0):
        process_job.apply(args=[str(job.id)], task_id="task-1")
    job.refresh_from_db()
    assert job.status == "succeeded" and job.attempts == 3
    messages = list(job.events.values_list("message", flat=True))
    assert sum("Retrying" in m for m in messages) == 2


def test_retryable_error_gives_up_after_max_attempts(job, settings):
    settings.JOB_MAX_ATTEMPTS = 3
    error = RetryableError("Storage down", error_code="STORAGE_ERROR")
    with mock.patch("api.tasks.jobs.run_pipeline", side_effect=error), \
            mock.patch("api.tasks.jobs.backoff_seconds", return_value=0):
        process_job.apply(args=[str(job.id)], task_id="task-1")
    job.refresh_from_db()
    assert job.status == "failed" and job.attempts == 3 and job.error_code == "STORAGE_ERROR"


def test_unknown_error_gets_generic_message(job):
    with mock.patch("api.tasks.jobs.run_pipeline", side_effect=KeyError("secret internal detail")):
        process_job.apply(args=[str(job.id)], task_id="task-1")
    job.refresh_from_db()
    assert job.status == "failed" and job.error_code == "UNKNOWN_ERROR"
    assert "secret" not in job.error_message


def test_backoff_grows_with_jitter():
    assert all(1 <= backoff_seconds(1) <= 8 for _ in range(50))
    assert all(10 <= backoff_seconds(3) <= 30 for _ in range(50))
    assert backoff_seconds(20) <= 180


# --- reaper / cleanup --------------------------------------------------------------------
def test_reaper_fails_stuck_jobs_only(job, settings):
    stuck = job
    job_state.transition(stuck.id, JobStatus.PROCESSING)
    limit = settings.JOB_TIME_LIMITS["video"]["hard"] + settings.JOB_REAPER_GRACE_S
    GenerationJob.objects.filter(id=stuck.id).update(started_at=timezone.now() - timedelta(seconds=limit + 5))
    fresh = GenerationJob.objects.create(client_id=CLIENT_A, asset=stuck.asset, platform="instagram",
                                         format_key="feed_square")
    job_state.transition(fresh.id, JobStatus.PROCESSING)

    assert reap_stuck_jobs()["reaped"] == 1
    stuck.refresh_from_db()
    fresh.refresh_from_db()
    assert stuck.status == "failed" and stuck.error_code == "TIMEOUT"
    assert fresh.status == "processing"


def test_cleanup_expires_old_outputs(job, storage, tmp_path, settings):
    src = tmp_path / "o.jpg"
    src.write_bytes(b"x")
    storage.upload_file(str(src), "outputs/a/b/output.jpg", "image/jpeg")
    job_state.transition(job.id, JobStatus.PROCESSING)
    job_state.transition(job.id, JobStatus.SUCCEEDED, output_key="outputs/a/b/output.jpg")
    GenerationJob.objects.filter(id=job.id).update(created_at=timezone.now() - timedelta(days=8))
    assert cleanup_old_files()["expired_jobs"] == 1
    job.refresh_from_db()
    assert job.expired and job.output_key == ""
    assert storage.object_size("outputs/a/b/output.jpg") is None
