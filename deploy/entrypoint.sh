#!/bin/sh
# Container entrypoint. Starts as root only to make mounted volumes writable (hosts such as Render
# mount persistent disks owned by root), then drops to the unprivileged `app` user for the real command.
set -e

if [ "$(id -u)" = "0" ]; then
  for dir in "${DATA_DIR:-/app/data}" "${MEDIA_ROOT:-/app/media}" /app/tmp; do
    mkdir -p "$dir"
    # Only the top level: a recursive chown of a large media folder would slow every start.
    [ "$(stat -c %U "$dir")" = "app" ] || chown app:app "$dir"
  done
  exec setpriv --reuid=app --regid=app --init-groups "$@"
fi

exec "$@"
