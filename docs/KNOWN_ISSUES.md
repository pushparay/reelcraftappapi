# Known issues / not done

- **Video smart crop is centre crop.** Images use an edge-energy "smart crop"; video crop mode centres the frame.
  Subject tracking would need per-shot analysis.
- **Local storage is single-host only.** It is fine for a single VM (`docker-compose.yml` shares one `media` volume
  between the API and the worker, and production refuses to start in local mode without `ALLOW_LOCAL_STORAGE=true`
  and an `https://` `PUBLIC_API_BASE_URL`). Anything with more than one host needs S3. The Django dev server logs
  request URLs, including local signed tokens; gunicorn and Caddy strip query strings.
- **Render deploy is single-instance.** SQLite and local media live on one persistent disk, so the API can't be
  scaled to several instances; switch to Postgres (`DATABASE_URL`) and S3 (`AWS_*`) to scale out. A Render free UI
  instance sleeps when idle (first load ~30-60 s).
- **Anonymous client id is not authentication.** Anyone who learns a browser's UUID can see that browser's jobs.
- **Crash re-delivery depends on how the worker dies.** If a pool child is killed, the task is re-queued straight
  away (`reject_on_worker_lost`). If the whole worker container is killed, the message is only re-delivered after
  the Redis visibility timeout (15 min); the reaper fails the job first (after ~7 min) so the user can retry.
- **Dev thread mode retries inline**: retries sleep up to 10 s in the worker thread instead of using Celery
  countdowns, and there is no reaper/cleanup without beat.
- **"Regenerate caption" doesn't re-render the hook** baked into the image/video; that needs a new job.
- **HEIC/AVIF uploads are not supported** (iPhone Safari usually converts to JPEG on upload); converting them would
  need `pillow-heif`.
- **No real AI key was available while building.** The Claude adapter is covered by mocked tests (valid
  JSON, repair retry, 429/5xx, refusal); the end-to-end runs used simulated copy.

## Fixed since the first version

- Celery + Redis + Postgres + Caddy are now exercised end to end: the production `docker-compose.yml` stack was
  built and the Playwright suite passed against it over HTTPS (this caught three deployment bugs: an unpinned
  `kombu`/`redis` mismatch, three services building one image tag, and `collectstatic` failing the new storage guard).
- S3 uploads use a pre-signed **POST** with `content-length-range`, so S3 itself rejects oversized files.
- Dependencies are fully pinned (`requirements.in` → compiled `requirements.txt`).
- A bad image no longer burns 3 retries (Pillow's `UnidentifiedImageError` is an `OSError`; only disk errors retry).
