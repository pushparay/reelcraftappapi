import tempfile
from pathlib import Path

from .base import *  # noqa: F401,F403

DEBUG = False
SECRET_KEY = "test-secret-key"
ALLOWED_HOSTS = ["*"]
DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": ":memory:"}}
CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}

_tmp = Path(tempfile.mkdtemp(prefix="reelcraft-test-"))
MEDIA_ROOT = _tmp / "media"
JOB_TEMP_DIR = _tmp / "jobs"
STORAGE_BACKEND = "local"
AWS_STORAGE_BUCKET_NAME = ""

CELERY_TASK_ALWAYS_EAGER = True
CELERY_TASK_EAGER_PROPAGATES = True
CELERY_BROKER_URL = "memory://"
CELERY_RESULT_BACKEND = "cache+memory://"
JOB_DISPATCH_MODE = "eager"
EAGER_RETRY_MAX_SLEEP_S = 0

AI_COPY_ENABLED = True  # most tests cover the copy step; flag-off behaviour has its own tests
ANTHROPIC_API_KEY = ""

REST_FRAMEWORK = {**REST_FRAMEWORK, "DEFAULT_THROTTLE_RATES": {  # noqa: F405
    **REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"],  # noqa: F405
    "client": "10000/hour", "ip": "10000/hour", "job_create_client": "1000/hour",
    "job_create_ip": "1000/hour", "upload_client": "1000/hour",
}}
MAX_CONCURRENT_JOBS_PER_CLIENT = 100
LOGGING["handlers"]["console"]["formatter"] = "plain"  # noqa: F405
LOG_LEVEL = "WARNING"
LOGGING["root"]["level"] = "WARNING"  # noqa: F405
