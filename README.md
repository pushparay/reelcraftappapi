# ReelCraft API (`reelcraftappapi`)

AI-powered social media content generator. Give it an image, a video or a product URL; it renders a
platform-ready post (Instagram feed / Story / Reel, TikTok video / photo, YouTube Shorts / thumbnail) at the exact
size and codec each platform expects, and writes the hook, caption and hashtags with AI.

The UI lives in [`reelcraftappui`](../reelcraftappui).

## Architecture

```mermaid
flowchart LR
  Browser -->|pages| NextJS[Next.js UI]
  Browser -->|REST + X-Client-Id| API[Django API]
  Browser -->|direct PUT/GET via pre-signed URLs| S3[(S3)]
  API --> PG[(Postgres)]
  API -->|enqueue on commit| Redis[(Redis)]
  Redis --> Worker[Celery worker]
  Beat[Celery beat: reaper + cleanup] --> Redis
  Worker --> Media[ffmpeg / Pillow]
  Worker --> AI[Claude / simulated]
  Worker --> Fetch[SSRF-safe URL fetcher]
  Worker --> S3
  Worker --> PG
```

Layering (see [CLAUDE.md](CLAUDE.md)): `controllers/v1` (thin DRF ViewSets + `@request_validator`) →
`services/v1` (business logic) → `models/v1`, with `adapters/v1` for S3, web fetching and AI providers. Responses
always use the envelope `{response_message, response_data, meta}`. Background design and failure handling are
explained in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Tech choices and why

| Choice | Why |
|---|---|
| Django + DRF + pydantic DTOs | Mature ORM/migrations; pydantic gives strict request validation and typed responses. |
| Celery + Redis | Rendering is long and CPU bound. Time limits, retries, `acks_late` re-delivery and beat scheduling come built in. |
| Direct-to-S3 uploads (pre-signed POST, 10 min) | 200MB videos never pass through Django; S3 enforces size and type; the bucket stays private. |
| ffmpeg (subprocess, arg lists) + Pillow | Industry standard, exact control over size, codec, fps, faststart; no shell injection. |
| `platform_formats.json` | One validated config drives API validation, the worker and the UI. New format = config change. |
| AI captions behind a feature flag (Claude via the Anthropic SDK; simulated without a key) | Captions aren't required by the brief, so they're opt-in. Structured JSON output validated with pydantic; simulated mode keeps the app working with no keys. |
| Anonymous client id | No sign-up friction for reviewers; every query is still scoped per browser. |

## Local setup in 5 commands

Requires Python 3.10 (e.g. via [uv](https://docs.astral.sh/uv/)). ffmpeg is used from `PATH`, or from the
`static-ffmpeg` dev dependency if not installed.

```bash
uv venv -p 3.10 .venv && uv pip install -p .venv/bin/python -r requirements-dev.txt
cp .env.sample .env
.venv/bin/python manage.py migrate
.venv/bin/python manage.py runserver        # http://localhost:8000/swagger/
cd ../reelcraftappui && npm install && npm run dev   # http://localhost:3000
```

With no `REDIS_URL`, jobs run in a background thread of the dev server and files are stored under `./media`
(served through signed, expiring URLs) — nothing else to install. For the full stack (Postgres, Redis, worker,
beat, HTTPS), run the production compose file locally — see "Launch on a single VM" below.

## Environment variables

All variables are documented in [.env.sample](.env.sample). The important ones:

| Variable | Purpose |
|---|---|
| `DJANGO_ENV` | `development` / `staging` / `production` (selects the settings module) |
| `SECRET_KEY`, `ALLOWED_HOSTS`, `CORS_ALLOWED_ORIGINS` | Required outside development |
| `DATABASE_URL` or `POSTGRES_*` | Database. When empty: SQLite (`db.sqlite3` in development, `$DATA_DIR/db.sqlite3` in production) |
| `DATA_DIR` | Persistent data directory (production SQLite file, beat schedule) — the disk mount on Render |
| `REDIS_URL` | Celery broker + DRF throttle cache; empty in dev = thread mode |
| `AWS_STORAGE_BUCKET_NAME`, `AWS_*` | S3 storage; empty = local storage (development only) |
| `PUBLIC_API_BASE_URL` | Absolute API URL used for local signed links |
| `AI_COPY_ENABLED` | **Feature flag** for AI captions (default `false`: no AI calls; only text the user types goes on the post) |
| `ANTHROPIC_API_KEY` | Used when the flag is on; without it the app uses labelled template copy |
| `*_SOFT_LIMIT_S`, `*_HARD_LIMIT_S`, `JOB_MAX_ATTEMPTS` | Worker time limits and retries |
| `THROTTLE_*`, `MAX_CONCURRENT_JOBS_PER_CLIENT` | Abuse limits |

## API

| Method | Path | |
|---|---|---|
| GET | `/api/v1/common/health/` | DB, Redis and storage checks (`?deep=0` for liveness) |
| GET | `/api/v1/common/ready/` | Worker readiness (a Celery worker answers ping) |
| GET | `/api/v1/common/config/` | Feature flags for the UI (no secrets) |
| GET | `/api/v1/platforms/` | Formats config for the UI |
| POST | `/api/v1/assets/upload_url/` | Validate type/size, return pre-signed PUT + asset id |
| POST | `/api/v1/assets/{id}/complete/` | Verify the uploaded object (size, magic bytes, probe) |
| POST | `/api/v1/assets/from_url/` | Check a link (safety + image / video file / product page; video-platform pages refused) and create a URL asset; the worker downloads it |
| POST | `/api/v1/jobs/` | Create a job (`Idempotency-Key` supported) |
| GET | `/api/v1/jobs/` · `/api/v1/jobs/{id}/` | History (paginated) · status, events, signed output URLs |
| POST | `/api/v1/jobs/{id}/retry/` · `cancel/` · `regenerate_copy/` | Job actions |
| DELETE | `/api/v1/jobs/{id}/` | Delete a finished job and its files |

Interactive docs: `/swagger/` (disabled in production unless `ENABLE_SWAGGER=true`). Every call except health,
platforms and signed file links needs an `X-Client-Id: <uuid>` header.

## Tests

```bash
.venv/bin/python -m pytest        # 128 tests: services, media, SSRF, state machine, API scoping, end to end
.venv/bin/flake8
```

Tests run against SQLite, local storage, eager jobs and the simulated AI provider. Media tests generate their
fixtures with ffmpeg/Pillow at runtime. The end-to-end tests drive the real upload → job → worker → verified
output flow for images, videos and URL imports.

## Launch on a single VM (whole product, one command)

[docker-compose.yml](docker-compose.yml) runs everything: Caddy (automatic HTTPS) → the Next.js UI and the
gunicorn API, a Celery worker and beat, Redis and Postgres. No AWS account is needed: files go on a shared volume
(set the `AWS_*` variables to switch to S3).

```bash
# on the VM, with reelcraftappapi and reelcraftappui checked out side by side
cd reelcraftappapi
cp .env.sample .env      # set SECRET_KEY, POSTGRES_PASSWORD, APP_DOMAIN, API_DOMAIN (DNS -> this VM)
docker compose up -d --build
curl https://$API_DOMAIN/api/v1/common/ready/    # {"ready": true, "workers": [...]}
```

Try the production stack locally with `APP_DOMAIN=app.localhost` and `API_DOMAIN=api.localhost` (Caddy issues
local certificates), then run the UI's Playwright suite against it:
`E2E_BASE_URL=https://app.localhost npm run test:e2e`.

Other options:
- **Render**: see below.
- **UI on Vercel**: remove the `ui` service and follow the UI README.
- One Docker image (two-stage build, ffmpeg from apt, non-root user) runs the API, the worker and beat.

## Deploy to Render

[render.yaml](render.yaml) is a Render Blueprint. On Render, web services and background workers run on separate
machines, so the API, the Celery worker and beat run together in **one container**
([deploy/start-single.sh](deploy/start-single.sh)) with a **persistent disk** at `/data` for the SQLite database
and the media files. Redis is Render's free Key Value service. No Postgres or S3 account is needed.

1. Push `reelcraftappapi` and `reelcraftappui` to GitHub, and put the UI repo's URL in `render.yaml`
   (`reelcraft-ui → repo`).
2. Render dashboard → **New → Blueprint** → choose the API repo. It creates `reelcraft-redis`, `reelcraft-api`
   (with the disk) and `reelcraft-ui`.
3. When asked for the `sync: false` values, fill in what you know; after the first deploy set:
   - `reelcraft-api` → `CORS_ALLOWED_ORIGINS` = the UI URL, e.g. `https://reelcraft-ui.onrender.com`
   - `reelcraft-ui` → `NEXT_PUBLIC_API_URL` = the API URL + `/api/v1`, e.g.
     `https://reelcraft-api.onrender.com/api/v1`, then **redeploy the UI** (the value is baked in at build time;
     Render passes environment variables to the Docker build as build args)
4. Optional: `AI_COPY_ENABLED=true` and `ANTHROPIC_API_KEY` on `reelcraft-api` for Claude captions.
5. Check `https://<api>/api/v1/common/health/` (database, storage, Redis) and `/api/v1/common/ready/` (worker).

`ALLOWED_HOSTS` and `PUBLIC_API_BASE_URL` are filled in automatically from Render's `RENDER_EXTERNAL_HOSTNAME` /
`RENDER_EXTERNAL_URL`. Render's health check uses `/healthz`, which answers before host validation. The container
starts as root only to take ownership of the mounted disk, then runs everything as the unprivileged `app` user;
if gunicorn or the worker dies, the container exits and Render restarts it.

Plans: the API needs a paid instance for the disk; `standard` (2 GB) is recommended for video, `starter` handles
images and short clips. The UI can run on `free`, but it sleeps after 15 minutes idle.

## CI

GitHub Actions ([.github/workflows/ci.yml](.github/workflows/ci.yml)) runs flake8 and the full pytest suite with
ffmpeg installed, then builds the production Docker image.

## Dependencies

Top-level packages live in `requirements.in`; `requirements.txt` is the fully pinned lock compiled from it:
`uv pip compile requirements.in --universal --python-version 3.10 -o requirements.txt`.

## Assumptions

- No accounts: an anonymous UUID per browser (`X-Client-Id`) scopes all data. It is an identifier, not a secret.
- Outputs and uploads are kept for 7 days, then deleted by the cleanup task.
- One input → one output per job; "make another format" reuses the same asset.
- Platform specs (sizes, durations, safe areas) are current public guidance and live in one JSON file.

## Limitations

See [docs/IMPLEMENTATION_NOTES.md](docs/IMPLEMENTATION_NOTES.md) (real vs simulated, trade-offs, roadmap) and
[docs/KNOWN_ISSUES.md](docs/KNOWN_ISSUES.md).

## Credits

Ideas and approaches were informed by these open-source projects (no code copied):

- **Reframe** (siddjs19/reframe) — platform presets and ffmpeg fit/fill logic
- **MoneyPrinterTurbo** (harry0703/MoneyPrinterTurbo) — caption/subtitle overlay approach for short videos
- **OpenShorts** (mutonby/openshorts) — the product-URL-to-short-video idea

Bundled font: DejaVu Sans Bold ([licence](api/assets/fonts/LICENSE-DejaVu.txt)).
