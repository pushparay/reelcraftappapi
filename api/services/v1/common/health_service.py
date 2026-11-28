import logging
import time

from django.conf import settings
from django.db import connection

from api.adapters.v1.storage import get_storage
from api.services.v1.common import features

logger = logging.getLogger(__name__)


def _timed(fn):
    started = time.monotonic()
    try:
        ok = bool(fn())
        error = None
    except Exception as exc:  # health checks must never raise
        ok, error = False, type(exc).__name__
    result = {"ok": ok, "latency_ms": int((time.monotonic() - started) * 1000)}
    if error:
        result["error"] = error
    return result


def _db():
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
        return cursor.fetchone()[0] == 1


def _redis():
    import redis

    client = redis.Redis.from_url(settings.CELERY_BROKER_URL, socket_connect_timeout=2, socket_timeout=2)
    return client.ping()


class HealthService:
    @staticmethod
    def check(deep=True):
        checks = {"database": _timed(_db)}
        if deep:
            checks["storage"] = _timed(lambda: get_storage().ping())
            if settings.JOB_DISPATCH_MODE == "celery":
                checks["redis"] = _timed(_redis)
        status = "ok" if all(c["ok"] for c in checks.values()) else "degraded"
        return {"status": status, "environment": settings.ENVIRONMENT, "checks": checks,
                "storage_backend": settings.STORAGE_BACKEND, "dispatch_mode": settings.JOB_DISPATCH_MODE,
                "ai_copy": features.ai_provider_status()}

    @staticmethod
    def worker_ready():
        """Readiness of the processing side: at least one Celery worker answers a ping."""
        if settings.JOB_DISPATCH_MODE != "celery":
            return {"ready": True, "mode": settings.JOB_DISPATCH_MODE, "workers": []}
        from reelcraftappapi.celery import app

        try:
            replies = app.control.ping(timeout=1.5) or []
        except Exception as exc:
            return {"ready": False, "mode": "celery", "workers": [], "error": type(exc).__name__}
        workers = [name for reply in replies for name in reply.keys()]
        return {"ready": bool(workers), "mode": "celery", "workers": workers}
