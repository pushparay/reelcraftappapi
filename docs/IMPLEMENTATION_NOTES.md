# Implementation notes

## What is real vs simulated

| Area | Status |
|---|---|
| Uploads (pre-signed POST to S3 with size/type policy, or signed PUT to local storage; server-side verification by size, magic bytes, Pillow/ffprobe) | Real |
| Image rendering (EXIF fix, sRGB, smart crop / pad / blur fill, safe-area hook overlay, JPEG q90) | Real (Pillow) |
| Video rendering (crop/pad/blur filtergraphs, trim, 30fps H.264/AAC, faststart, drawtext overlay, progress) | Real (ffmpeg) |
| Output verification (dimensions, codec, pix_fmt, fps, duration, AAC, faststart, size) | Real |
| URL import (SSRF guard; link checked when added: direct image → image formats, direct video file → video formats, product page → OpenGraph / product JSON-LD image; video-platform pages refused) | Real |
| Captions & hashtags | **Behind the `AI_COPY_ENABLED` feature flag (off by default)**: off means no AI calls and no caption step. On: real with Claude (`ANTHROPIC_API_KEY`); **simulated** (deterministic templates) when the key is missing. The job records the provider, and the UI labels simulated copy. |
| Vision description of images without text | Real providers only |
| Retries, time limits, reaper, retention cleanup | Real (Celery + beat). In dev "thread" mode there is no beat, so no reaper. |

## Trade-offs

**Celery vs a simple DB queue.** A Postgres `SKIP LOCKED` queue would drop Redis from the stack, but we would have to
re-implement time limits that actually kill work, retry countdowns, re-delivery after crashes and scheduling.
Media rendering is exactly the workload Celery is good at, so the extra service is worth it. Redis is reused for
throttling.

**Polling vs SSE/WebSockets.** The UI polls `GET /jobs/{id}` every 1.5s while a job is active, backs off on errors
and stops in hidden tabs. A job takes seconds to a few minutes, so polling costs a handful of cheap indexed reads per
job and needs no extra infrastructure (sticky connections, channel layers). SSE is the planned upgrade once there are
many concurrent users.

**Anonymous client id vs real auth.** The brief does not require accounts, and sign-up friction would hurt a review.
All queries are scoped by the client id, so users only see their own work. It is not a security boundary against
someone who learns the id; real auth is the first item on the roadmap.

**Server-side ffmpeg vs a hosted render API.** Running ffmpeg ourselves gives exact control over output (codec,
faststart, safe areas), no per-minute vendor cost and no data leaving our storage. The cost is CPU-heavy workers
that we have to size and scale; a hosted API would be faster to scale for spiky load.

**Text overlay via drawtext vs pre-rendered PNG.** drawtext keeps video overlay in one ffmpeg pass. The text is
passed through `textfile=` with `expansion=none`, one filter per line, so nothing user/AI-written is ever parsed by
the filtergraph and it works on older ffmpeg builds (no `text_align`).

**Copy before render.** The AI step runs before rendering so the generated hook can be drawn on the image/video.
"Regenerate caption" re-runs only the text; the rendered hook stays as is (re-rendering is a new job).

**Why captions are a feature flag.** The brief asks for correctly sized images and videos; captions are an extra.
Keeping them behind `AI_COPY_ENABLED` means the core flow never depends on an AI provider, the default deployment
needs no AI key, and turning it on is one environment variable. The UI reads `GET /common/config/` and hides the
tone picker and caption panel when it is off.

**Why YouTube/TikTok/Instagram links are refused.** Their pages don't expose a plain video file; getting the video
means stream-ripping (e.g. `yt-dlp`), which breaks those platforms' terms and usually the creator's copyright. Rather
than silently turning the link into its thumbnail (what a generic page import would do), the app recognises these
hosts when the link is added — and again after redirects, so link shorteners can't bypass it — and tells the user to
upload the clip with Add Video. Direct links to video files (`.mp4`, `.mov`, `.webm`) are supported.

**SQLite in production (single container) vs Postgres.** On Render the API, worker and beat share one container
and a persistent disk, so SQLite (WAL mode) and local file storage are enough and need no extra accounts. The cost:
one host only, and a request and a job writing at the same moment briefly queue behind each other. Moving to Render
Postgres + S3 is configuration only (`DATABASE_URL`, `AWS_*`), after which the worker can run as its own service
and scale out.

## Known issues

See [KNOWN_ISSUES.md](KNOWN_ISSUES.md).

## What to build next (priority order)

1. **Auth + workspaces** — accounts, team workspaces, real authorization instead of the anonymous client id.
2. **SSE progress** — push job events instead of polling.
3. **Brand kits** — logo watermark, brand fonts/colours, saved tone of voice.
4. **AI-generated b-roll / voiceover** — turn a single product image into a multi-shot short with narration.
5. **Direct publishing** — Instagram Graph API, TikTok Content Posting API, YouTube Data API scheduling.
6. **Autoscaled GPU workers** — separate queues for image/video, autoscale on queue depth, hardware encoding.
