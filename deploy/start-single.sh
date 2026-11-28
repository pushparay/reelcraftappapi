#!/bin/bash
# Single-container mode (e.g. Render): migrations, then gunicorn + a Celery worker with embedded beat
# (reaper + cleanup) in one container. If either process exits, the container exits so the platform
# restarts it — nothing keeps running half-broken.
set -euo pipefail

python manage.py migrate --noinput

celery -A reelcraftappapi worker --beat --loglevel=INFO \
  --concurrency="${WORKER_CONCURRENCY:-1}" --max-tasks-per-child=50 -O fair \
  --schedule="${DATA_DIR:-/app/data}/celerybeat-schedule" &
worker=$!

gunicorn reelcraftappapi.wsgi:application -c gunicorn.conf.py &
web=$!

trap 'kill -TERM "$worker" "$web" 2>/dev/null' TERM INT
wait -n "$worker" "$web"
status=$?
echo "A process exited (status $status); stopping the container" >&2
kill -TERM "$worker" "$web" 2>/dev/null || true
wait || true
exit "$status"
