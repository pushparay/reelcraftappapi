import os

from .base import *  # noqa: F401,F403
from .base import BASE_DIR, DATABASES, SECRET_KEY, env_bool, sqlite_database

DEBUG = env_bool("DEBUG", True)
SECRET_KEY = SECRET_KEY or "dev-insecure-secret-key-change-me"
ALLOWED_HOSTS = ["*"]

# SQLite fallback when no database variables are configured.
if not DATABASES:
    DATABASES["default"] = sqlite_database(BASE_DIR / "db.sqlite3")

# Without Redis, run jobs in a background thread of the dev server so the whole flow
# (including progress polling) works with nothing but `python manage.py runserver`.
JOB_DISPATCH_MODE = os.getenv("JOB_DISPATCH_MODE", "celery" if os.getenv("REDIS_URL") else "thread")

LOGGING["handlers"]["console"]["formatter"] = os.getenv("LOG_FORMAT", "plain")  # noqa: F405
