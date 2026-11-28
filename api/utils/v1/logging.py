"""
Structured logging. Every log line carries job_id when one is bound with `job_log_context`,
so a single job can be followed across API, worker and retries.
"""
import contextlib
import contextvars
import json
import logging
from datetime import datetime, timezone

_job_id = contextvars.ContextVar("job_id", default="-")


@contextlib.contextmanager
def job_log_context(job_id):
    token = _job_id.set(str(job_id))
    try:
        yield
    finally:
        _job_id.reset(token)


class JobContextFilter(logging.Filter):
    def filter(self, record):
        if not hasattr(record, "job_id"):
            record.job_id = _job_id.get()
        return True


class JsonFormatter(logging.Formatter):
    def format(self, record):
        payload = {
            "ts": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "job_id": getattr(record, "job_id", "-"),
            "msg": record.getMessage(),
        }
        for key in ("stage", "status", "attempt", "error_code", "duration_ms"):
            if hasattr(record, key):
                payload[key] = getattr(record, key)
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)
