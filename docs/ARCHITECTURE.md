# Architecture

```mermaid
flowchart LR
  B[Browser] -->|pages, JS| UI[Next.js UI]
  B -->|JSON + X-Client-Id| API[Django API]
  B -->|PUT/GET pre-signed URLs| S3[(S3 / object storage)]
  API --> PG[(Postgres)]
  API -->|enqueue on commit| R[(Redis broker)]
  R --> W[Celery worker]
  BEAT[Celery beat] -->|reaper, cleanup| R
  W --> FF[ffmpeg / Pillow]
  W --> AI[AI copy: Claude / simulated]
  W --> WEB[SSRF-safe URL fetcher]
  W --> S3
  W --> PG
```

## Request flow

1. `POST /assets/upload_url/` validates the declared type/size and returns a pre-signed PUT (10 min). The browser
   uploads straight to storage — large videos never pass through Django.
2. `POST /assets/{id}/complete/` checks the real object: size, magic bytes, Pillow/ffprobe probe.
3. `POST /jobs/` validates the format against the input (config driven) and inserts a `queued` job; the Celery
   task is enqueued in `transaction.on_commit` so the worker never sees an uncommitted row.
4. The worker runs `download → analyse (probe + AI copy) → render → verify → upload`, updating progress/stage.
5. The UI polls `GET /jobs/{id}/` every 1.5s until a terminal status, then shows signed output URLs.

## Why Celery + Redis

Rendering a 3-minute 1080×1920 video takes tens of seconds to minutes and is CPU bound: it must not run inside a
web request. Celery gives us, out of the box, the things a hand-rolled DB queue would need to re-implement:
per-task soft/hard time limits that kill runaway work, retries with countdowns, `acks_late` re-delivery,
beat scheduling for the reaper, and horizontal scaling by just adding worker processes. Redis is a cheap, fast
broker that we also reuse for DRF throttling. The trade-off (an extra moving part vs. a Postgres
`SELECT … FOR UPDATE SKIP LOCKED` queue) is acceptable for a media workload, and the worker image is the same as
the API image.

## Why `acks_late` (+ `reject_on_worker_lost`, prefetch 1)

By default Celery acknowledges a message when a worker *receives* it; if the worker is OOM-killed mid-render the
job is lost and sits in `processing` forever. With `task_acks_late=True` the message is acknowledged only after
the task returns, and `task_reject_on_worker_lost=True` puts it back on the queue when the child process dies.
`worker_prefetch_multiplier=1` stops one worker from hoarding long video tasks while others are idle.

The price of at-least-once delivery is that a task can run twice, so `process_job` is **idempotent**:

- `job_state.claim()` takes a row lock; it skips finished/cancelled jobs, and only resumes a `processing` job if the
  delivery carries the **same Celery task id** the job was dispatched with (a re-delivery). A stale message from an
  older dispatch (e.g. before a user retry) is ignored.
- Outputs are written to deterministic keys (`outputs/{client}/{job}/output.*`), so a re-run overwrites rather than
  duplicates.
- The Redis `visibility_timeout` (900s) is longer than the longest hard limit + grace, so Redis never re-delivers a
  task that is still legitimately running.

## Why a reaper

Time limits and re-delivery cover most failures, but not all: a host can disappear, Redis can be flushed, or a
re-delivered message can hit the max attempts. The UI must never spin forever, so a beat task runs every minute
and fails any job still `processing` after `VIDEO_HARD_LIMIT_S + JOB_REAPER_GRACE_S` with `error_code=TIMEOUT`
(the user sees a clear message and a Retry button). It also re-dispatches jobs stuck in `queued` for over 30 min
(lost broker message); the task-id check in `claim()` makes that safe.

## Error taxonomy

| Class | Examples | Behaviour |
|---|---|---|
| `RetryableError` | network, S3 5xx, AI 429/5xx, website timeout | job → `queued`, retry with exponential backoff + jitter, max 3 attempts |
| `PermanentError` | corrupt file, unsupported codec, image into a video-only format, blocked URL | fail now with a stable `error_code` + friendly message |
| `JobCancelled` | user pressed Cancel | stop quietly; ffmpeg is killed |
| `SoftTimeLimitExceeded` | render too slow | fail with `TIMEOUT` |
| anything else | bugs | fail with a generic message; full traceback in logs only |

## Job state machine

```
queued ──► processing ──► succeeded
  │            │ ├──────► failed ──(user retry)──► queued
  │            │ └──(retryable error, auto)──► queued
  └──► cancelled ◄──┘
```

Every transition happens in one transaction with `select_for_update`, and writes a `JobEvent` row — the UI timeline
is rendered from those events.

## Observability

Logs are JSON lines with `job_id` bound for the whole task (`utils/v1/logging.py`), so one job can be traced across
retries. Signed URLs are never logged (gunicorn's access log omits query strings).
