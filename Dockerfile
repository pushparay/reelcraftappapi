# ---- Stage 1: build wheels --------------------------------------------------------
FROM python:3.10-slim-bookworm AS builder

ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /build
RUN apt-get update && apt-get install -y --no-install-recommends build-essential libpq-dev \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN pip wheel --wheel-dir /wheels -r requirements.txt

# ---- Stage 2: runtime --------------------------------------------------------------
FROM python:3.10-slim-bookworm AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1 \
    DJANGO_ENV=production LOG_FORMAT=json
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg libpq5 curl \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system app && useradd --system --gid app --home /app app
WORKDIR /app
COPY --from=builder /wheels /wheels
RUN pip install --no-index --find-links=/wheels /wheels/* && rm -rf /wheels
COPY --chown=app:app . .
RUN mkdir -p /app/tmp/jobs /app/media /app/data /app/staticfiles \
    && chown -R app:app /app/tmp /app/media /app/data /app/staticfiles \
    && SECRET_KEY=build DATABASE_URL=sqlite:////tmp/build.db ALLOWED_HOSTS=build DJANGO_ENV=production \
       ALLOW_LOCAL_STORAGE=true PUBLIC_API_BASE_URL=https://build \
       python manage.py collectstatic --noinput
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s CMD curl -fsS "http://localhost:${PORT:-8000}/healthz" || exit 1
# The entrypoint fixes volume ownership, then runs the command as the unprivileged `app` user.
ENTRYPOINT ["/app/deploy/entrypoint.sh"]
# The same image runs the API (default), the worker, beat, or everything in one container
# (deploy/start-single.sh, used on Render).
CMD ["gunicorn", "reelcraftappapi.wsgi:application", "-c", "gunicorn.conf.py"]
