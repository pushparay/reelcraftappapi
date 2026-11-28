# CLAUDE.md — reelcraftappapi

Django 4.2 + DRF + pydantic 1.10 API for ReelCraft (AI social content generator), with a Celery + Redis worker.
Read this before changing code; follow the layering exactly.

## Layering rules

```
request ─► controllers/v1 (ViewSet) ─► services/v1 (business logic) ─► models/v1 (ORM)
                                            └─► adapters/v1 (external systems: S3, HTTP fetch, AI providers)
```

- **controllers/v1** — thin ViewSets. Every action is decorated with `@request_validator(...)` from
  `utils/v1/main_validator.py` and returns `ok(...)` from `controllers/v1/base.py`. No ORM queries, no business
  rules, no try/except for app errors here.
- **request_validator** — reads `X-Client-Id` (UUID, required unless `require_client=False`) into
  `kwargs["client_id"]`, `Idempotency-Key` into `kwargs["idempotency_key"]`, parses the body into the pydantic
  request DTO (`kwargs["request_data"]`) or query string (`kwargs["query_data"]`), and converts typed exceptions
  into the error envelope.
- **Response envelope** — always `{response_message, response_data, meta}` (`utils/v1/base_response.py`).
  Errors put a stable `meta.error_code` that the UI maps to friendly copy.
- **serializers/v1/requests|response** — pydantic DTOs only (`RequestBaseModel` forbids unknown fields;
  `ResponseBaseModel` uses `orm_mode`). Never return model instances or DRF serializers.
- **services/v1** — all business logic. Raise exceptions from `helpers/v1/exceptions` (`ValidationException`,
  `NotFoundException`, `ConflictException`, ...). Every query **must be scoped by `client_id`**.
- **adapters/v1** — wrap external services behind an interface (`storage`, `web_fetch`, `ai`). Adapters raise
  `RetryableError` for transient failures and `PermanentError` for bad input. Never log signed URLs or secrets.
- **services/v1/media** — pure functions (Pillow / ffmpeg). No Django imports, so they can be unit tested.
  ffmpeg/ffprobe are always run with argument lists, never `shell=True`.
- **urls/v1/router_v1.py** — register ViewSets with `register(prefix, ViewSet)`.
- **config/v1/platform_formats/platform_formats.json** — single source of truth for output formats. Adding a
  platform/format is a config change; it is validated at startup by `FormatsService`.

## Jobs

- State machine in `services/v1/jobs/job_state.py` — only use `transition()`, `claim()`, `set_stage()`,
  `set_progress()`, `fail()`. Never set `job.status` directly. Every transition writes a `JobEvent`.
- Enqueue with `services/v1/jobs/dispatch.enqueue(job)` (uses `transaction.on_commit`).
- Task `api.tasks.jobs.process_job` must stay idempotent. Error taxonomy: `RetryableError` → retry with
  backoff (max `JOB_MAX_ATTEMPTS`), `PermanentError` → fail now with a user-safe message, anything else → generic
  failure + traceback in logs only.
- Beat tasks in `api/tasks/maintenance.py`: reaper (every minute) and retention cleanup.

## Conventions

- Python 3.10, flake8 (max line 120). Conventional commits (`feat:`, `fix:`, `chore:`, `docs:`, `test:`).
- Tests: `pytest` (settings `reelcraftappapi.settings.test`, eager jobs, local storage, simulated AI).
  Add tests for every new service behaviour and for client scoping.
- Settings split: `base / development / staging / production / test / s3`, chosen with `DJANGO_ENV`.

## Commands

```bash
uv venv -p 3.10 .venv && uv pip install -p .venv/bin/python -r requirements-dev.txt
.venv/bin/python manage.py migrate
.venv/bin/python manage.py runserver          # jobs run in a thread when REDIS_URL is unset
.venv/bin/python -m pytest
.venv/bin/flake8
celery -A reelcraftappapi worker -l INFO      # with REDIS_URL set
celery -A reelcraftappapi beat -l INFO
```
