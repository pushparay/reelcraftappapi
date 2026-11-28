import logging
import os

from django.core.exceptions import ImproperlyConfigured

from .base import *  # noqa: F401,F403
from .base import (
    DATA_DIR,
    DATABASES,
    SECRET_KEY,
    STORAGE_BACKEND,
    env_bool,
    env_int,
    env_list,
    sqlite_database,
)

DEBUG = False

if not SECRET_KEY:
    raise ImproperlyConfigured("SECRET_KEY must be set outside development")

# Database: Postgres via DATABASE_URL / POSTGRES_*; otherwise SQLite in DATA_DIR. SQLite suits a single host
# (API + worker in one container, as on Render) — not several hosts sharing one database.
if not DATABASES:
    DATABASES["default"] = sqlite_database(DATA_DIR / "db.sqlite3")
    logging.getLogger(__name__).info("No DATABASE_URL set: using SQLite at %s", DATA_DIR / "db.sqlite3")

# Render injects its public hostname/URL; use them so a Render deploy needs no manual host settings.
RENDER_EXTERNAL_HOSTNAME = os.getenv("RENDER_EXTERNAL_HOSTNAME", "")
ALLOWED_HOSTS = env_list("ALLOWED_HOSTS") + ([RENDER_EXTERNAL_HOSTNAME] if RENDER_EXTERNAL_HOSTNAME else [])
if not ALLOWED_HOSTS:
    raise ImproperlyConfigured("ALLOWED_HOSTS must be set outside development")
if not os.getenv("PUBLIC_API_BASE_URL") and os.getenv("RENDER_EXTERNAL_URL"):
    PUBLIC_API_BASE_URL = os.environ["RENDER_EXTERNAL_URL"].rstrip("/")
# Container-internal health checks (Docker HEALTHCHECK, Caddy) reach gunicorn by these names.
ALLOWED_HOSTS += ["localhost", "127.0.0.1", "api"]

# CORS is limited to the UI origin(s) only.
CORS_ALLOWED_ORIGINS = env_list("CORS_ALLOWED_ORIGINS")
CORS_ALLOW_ALL_ORIGINS = False

JOB_DISPATCH_MODE = "celery"

# Storage: S3 for multi-host deployments. Local storage is allowed on a single host only when
# the API and the worker share MEDIA_ROOT (docker-compose.yml mounts one volume into both).
if STORAGE_BACKEND == "local":
    if not env_bool("ALLOW_LOCAL_STORAGE", False):
        raise ImproperlyConfigured(
            "Set AWS_STORAGE_BUCKET_NAME for S3, or ALLOW_LOCAL_STORAGE=true on a single host whose API "
            "and worker share MEDIA_ROOT."
        )
    if not PUBLIC_API_BASE_URL.startswith("https://"):
        raise ImproperlyConfigured("PUBLIC_API_BASE_URL must be https:// in production (signed file links).")

# --- HTTPS / security headers ---
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = env_bool("SECURE_SSL_REDIRECT", True)
SECURE_REDIRECT_EXEMPT = [r"^api/v1/common/health/$", r"^api/v1/common/ready/$"]
SECURE_HSTS_SECONDS = env_int("SECURE_HSTS_SECONDS", 31536000)
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"
X_FRAME_OPTIONS = "DENY"

USE_X_FORWARDED_HOST = env_bool("USE_X_FORWARDED_HOST", False)
NUM_PROXIES = env_int("NUM_PROXIES", 1)
REST_FRAMEWORK["NUM_PROXIES"] = NUM_PROXIES  # noqa: F405

# Swagger is handy on staging; hide it in production unless explicitly enabled.
ENABLE_SWAGGER = env_bool("ENABLE_SWAGGER", os.getenv("DJANGO_ENV") == "staging")

# The API uses no cookies or sessions (identity is the X-Client-Id header), so there is no ambient
# credential for CSRF to protect; CsrfViewMiddleware is intentionally not installed.
SILENCED_SYSTEM_CHECKS = ["security.W003"]
