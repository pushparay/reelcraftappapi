"""
Base settings shared by every environment.
Environment specific files (development / staging / production / test) import * from here
and override what they need. Never put secrets in this file: read them from the environment.
"""
import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent.parent
load_dotenv(BASE_DIR / ".env")


def env_bool(name, default=False):
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


def env_int(name, default):
    try:
        return int(os.getenv(name, default))
    except (TypeError, ValueError):
        return default


def env_list(name, default=""):
    return [item.strip() for item in os.getenv(name, default).split(",") if item.strip()]


ENVIRONMENT = os.getenv("DJANGO_ENV", "development").lower()
SECRET_KEY = os.getenv("SECRET_KEY", "")
DEBUG = env_bool("DEBUG", False)
ALLOWED_HOSTS = env_list("ALLOWED_HOSTS", "localhost,127.0.0.1")

# ------------------------------------------------------------------------------
# Applications
# ------------------------------------------------------------------------------
INSTALLED_APPS = [
    "django.contrib.contenttypes",
    "django.contrib.auth",
    "django.contrib.staticfiles",
    "corsheaders",
    "rest_framework",
    "drf_yasg",
    "api.apps.ApiConfig",
]

MIDDLEWARE = [
    "api.utils.v1.middleware.LivenessMiddleware",  # first: /healthz answers before host validation
    "django.middleware.security.SecurityMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "reelcraftappapi.urls"
WSGI_APPLICATION = "reelcraftappapi.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {"context_processors": ["django.template.context_processors.request"]},
    }
]

# ------------------------------------------------------------------------------
# Database: DATABASE_URL wins, otherwise discrete POSTGRES_* variables.
# development.py falls back to SQLite when neither is set.
# ------------------------------------------------------------------------------
DATABASES = {}
if os.getenv("DATABASE_URL"):
    import dj_database_url

    DATABASES["default"] = dj_database_url.parse(os.environ["DATABASE_URL"], conn_max_age=60)
elif os.getenv("POSTGRES_DB"):
    DATABASES["default"] = {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": os.getenv("POSTGRES_DB"),
        "USER": os.getenv("POSTGRES_USER", "postgres"),
        "PASSWORD": os.getenv("POSTGRES_PASSWORD", ""),
        "HOST": os.getenv("POSTGRES_HOST", "localhost"),
        "PORT": os.getenv("POSTGRES_PORT", "5432"),
        "CONN_MAX_AGE": 60,
    }

# Persistent data directory (SQLite file, local media) — a mounted disk in single-host deployments.
DATA_DIR = Path(os.getenv("DATA_DIR", BASE_DIR / "data"))


def sqlite_database(path):
    """SQLite config used when no database server is configured (WAL mode is enabled in api/apps.py)."""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    return {"ENGINE": "django.db.backends.sqlite3", "NAME": str(path), "OPTIONS": {"timeout": 20}}


DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = False
USE_TZ = True

STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
MEDIA_ROOT = Path(os.getenv("MEDIA_ROOT", BASE_DIR / "media"))

# Request bodies: uploads never go through Django in S3 mode; in local mode the signed
# upload view streams the body itself, so keep the in-memory limit small.
DATA_UPLOAD_MAX_MEMORY_SIZE = 2 * 1024 * 1024

# ------------------------------------------------------------------------------
# DRF
# ------------------------------------------------------------------------------
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.AllowAny"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "EXCEPTION_HANDLER": "api.utils.v1.http_response.drf_exception_handler",
    "UNAUTHENTICATED_USER": None,
    "DEFAULT_THROTTLE_CLASSES": [
        "api.utils.v1.throttling.ClientIdRateThrottle",
        "api.utils.v1.throttling.IpRateThrottle",
    ],
    "DEFAULT_THROTTLE_RATES": {
        "client": os.getenv("THROTTLE_CLIENT_RATE", "600/hour"),
        "ip": os.getenv("THROTTLE_IP_RATE", "1200/hour"),
        "job_create_client": os.getenv("THROTTLE_JOBS_PER_CLIENT", "20/hour"),
        "job_create_ip": os.getenv("THROTTLE_JOBS_PER_IP", "60/hour"),
        "upload_client": os.getenv("THROTTLE_UPLOADS_PER_CLIENT", "60/hour"),
    },
}

SWAGGER_SETTINGS = {
    "USE_SESSION_AUTH": False,
    "SECURITY_DEFINITIONS": {
        "ClientId": {"type": "apiKey", "in": "header", "name": "X-Client-Id"},
    },
}

# ------------------------------------------------------------------------------
# CORS: the UI talks to the API from another origin.
# ------------------------------------------------------------------------------
CORS_ALLOWED_ORIGINS = env_list("CORS_ALLOWED_ORIGINS", "http://localhost:3000")
CORS_URLS_REGEX = r"^/api/.*$"
CORS_ALLOW_HEADERS = [
    "accept",
    "content-type",
    "x-client-id",
    "idempotency-key",
]
CORS_EXPOSE_HEADERS = ["retry-after"]

# ------------------------------------------------------------------------------
# Cache (DRF throttling) and Redis
# ------------------------------------------------------------------------------
REDIS_URL = os.getenv("REDIS_URL", "redis://localhost:6379/0")
if os.getenv("CACHE_URL") or os.getenv("REDIS_URL"):
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.redis.RedisCache",
            "LOCATION": os.getenv("CACHE_URL", REDIS_URL),
        }
    }
else:
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}

# ------------------------------------------------------------------------------
# Celery
# ------------------------------------------------------------------------------
CELERY_BROKER_URL = os.getenv("CELERY_BROKER_URL", REDIS_URL)
CELERY_RESULT_BACKEND = os.getenv("CELERY_RESULT_BACKEND", REDIS_URL)
CELERY_TASK_ALWAYS_EAGER = env_bool("CELERY_TASK_ALWAYS_EAGER", False)
CELERY_TASK_EAGER_PROPAGATES = True
CELERY_TASK_ACKS_LATE = True
CELERY_TASK_REJECT_ON_WORKER_LOST = True
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_TASK_SERIALIZER = "json"
CELERY_RESULT_SERIALIZER = "json"
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_RESULT_EXPIRES = 3600
CELERY_TASK_TRACK_STARTED = True
CELERY_WORKER_SEND_TASK_EVENTS = True

# Per job-kind time limits (seconds). Applied per task call in services/v1/jobs/dispatch.py
JOB_TIME_LIMITS = {
    "image": {"soft": env_int("IMAGE_SOFT_LIMIT_S", 60), "hard": env_int("IMAGE_HARD_LIMIT_S", 90)},
    "video": {"soft": env_int("VIDEO_SOFT_LIMIT_S", 300), "hard": env_int("VIDEO_HARD_LIMIT_S", 360)},
}
# Extra seconds the reaper waits beyond the hard limit before declaring a job dead.
JOB_REAPER_GRACE_S = env_int("JOB_REAPER_GRACE_S", 60)
JOB_MAX_ATTEMPTS = env_int("JOB_MAX_ATTEMPTS", 3)
EAGER_RETRY_MAX_SLEEP_S = env_int("EAGER_RETRY_MAX_SLEEP_S", 10)
JOB_RETENTION_DAYS = env_int("JOB_RETENTION_DAYS", 7)
JOB_TEMP_MAX_AGE_HOURS = env_int("JOB_TEMP_MAX_AGE_HOURS", 6)
MAX_CONCURRENT_JOBS_PER_CLIENT = env_int("MAX_CONCURRENT_JOBS_PER_CLIENT", 3)

# The Redis visibility timeout must be longer than the longest hard limit plus the
# reaper grace, otherwise Redis re-delivers tasks that are still legitimately running.
CELERY_BROKER_TRANSPORT_OPTIONS = {"visibility_timeout": env_int("CELERY_VISIBILITY_TIMEOUT_S", 900)}

CELERY_BEAT_SCHEDULE = {
    "reap-stuck-jobs": {"task": "api.tasks.maintenance.reap_stuck_jobs", "schedule": 60.0},
    "cleanup-old-files": {"task": "api.tasks.maintenance.cleanup_old_files", "schedule": 3600.0},
}

# ------------------------------------------------------------------------------
# Storage (see settings/s3.py) and media processing
# ------------------------------------------------------------------------------
from .s3 import *  # noqa: E402,F401,F403

JOB_TEMP_DIR = Path(os.getenv("JOB_TEMP_DIR", BASE_DIR / "tmp" / "jobs"))
FFMPEG_BIN = os.getenv("FFMPEG_BIN", "")
FFPROBE_BIN = os.getenv("FFPROBE_BIN", "")
FONT_PATH = os.getenv("FONT_PATH", str(BASE_DIR / "api" / "assets" / "fonts" / "DejaVuSans-Bold.ttf"))

UPLOAD_LIMITS = {
    "image": {
        "max_bytes": env_int("MAX_IMAGE_BYTES", 15 * 1024 * 1024),
        "mime_types": ["image/jpeg", "image/png", "image/webp"],
    },
    "video": {
        "max_bytes": env_int("MAX_VIDEO_BYTES", 200 * 1024 * 1024),
        "mime_types": ["video/mp4", "video/quicktime", "video/webm"],
    },
}
MAX_INPUT_VIDEO_DURATION_S = env_int("MAX_INPUT_VIDEO_DURATION_S", 900)

# URL import limits (SSRF protected fetcher)
WEB_FETCH = {
    "connect_timeout_s": 5,
    "total_timeout_s": 15,
    "max_redirects": 3,
    "max_html_bytes": 5 * 1024 * 1024,
    "max_image_bytes": 15 * 1024 * 1024,
    "max_video_bytes": env_int("MAX_VIDEO_BYTES", 200 * 1024 * 1024),
    # Identifies us honestly in the format most sites accept (some block agents containing URLs).
    "user_agent": os.getenv("WEB_FETCH_USER_AGENT", "Mozilla/5.0 (compatible; ReelCraftBot/1.0)"),
}

# ------------------------------------------------------------------------------
# AI copywriting
# ------------------------------------------------------------------------------
# Feature flag: AI-written hook/caption/hashtags. Off = no AI calls at all; posts only carry text the user typed.
# On = Claude writes the copy using ANTHROPIC_API_KEY; without a key, labelled template copy is used.
AI_COPY_ENABLED = env_bool("AI_COPY_ENABLED", False)
ANTHROPIC_API_KEY = os.getenv("ANTHROPIC_API_KEY", "")
ANTHROPIC_MODEL = os.getenv("ANTHROPIC_MODEL", "claude-opus-5-5")
AI_TIMEOUT_S = env_int("AI_TIMEOUT_S", 20)
AI_MAX_INPUT_CHARS = env_int("AI_MAX_INPUT_CHARS", 2000)

# ------------------------------------------------------------------------------
# Logging: one JSON object per line with job_id when known.
# ------------------------------------------------------------------------------
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {"job_context": {"()": "api.utils.v1.logging.JobContextFilter"}},
    "formatters": {
        "json": {"()": "api.utils.v1.logging.JsonFormatter"},
        "plain": {"format": "%(asctime)s %(levelname)s %(name)s job_id=%(job_id)s %(message)s"},
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "filters": ["job_context"],
            "formatter": os.getenv("LOG_FORMAT", "json"),
        }
    },
    "root": {"handlers": ["console"], "level": LOG_LEVEL},
    "loggers": {
        "django.request": {"level": "WARNING"},
        "botocore": {"level": "WARNING"},
        "urllib3": {"level": "WARNING"},
        "httpx": {"level": "WARNING"},
    },
}

# How jobs are dispatched: celery (Redis worker), thread (dev server without Redis) or eager (tests).
JOB_DISPATCH_MODE = os.getenv("JOB_DISPATCH_MODE", "celery")
ENABLE_SWAGGER = env_bool("ENABLE_SWAGGER", True)
