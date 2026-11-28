"""
Enqueue a job for processing, always after the surrounding transaction commits so the
worker can never pick up a job row that isn't visible yet.
"""
import logging
import threading
import uuid

from django.conf import settings
from django.db import transaction


logger = logging.getLogger(__name__)


def time_limits_for(job):
    return settings.JOB_TIME_LIMITS["video" if job.asset.input_kind == "video" else "image"]


def enqueue(job):
    from api.tasks.jobs import process_job

    task_id = str(uuid.uuid4())
    job.task_id = task_id
    job.save(update_fields=["task_id", "updated_at"])
    limits = time_limits_for(job)
    args = [str(job.id)]
    mode = getattr(settings, "JOB_DISPATCH_MODE", "celery")

    def _send():
        if mode == "celery":
            process_job.apply_async(args=args, task_id=task_id,
                                    soft_time_limit=limits["soft"], time_limit=limits["hard"])
        elif mode == "thread":
            # Development without Redis: run in a daemon thread of the dev server.
            threading.Thread(target=process_job.apply, kwargs={"args": args, "task_id": task_id},
                             daemon=True).start()
        else:  # eager (tests)
            process_job.apply(args=args, task_id=task_id)

    transaction.on_commit(_send)
    return task_id
