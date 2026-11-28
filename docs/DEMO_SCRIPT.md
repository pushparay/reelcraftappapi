# Demo script (≈ 4.5 minutes, limit is 5)

**Before recording:** open the live app, have ready (1) a public product page URL, (2) a 20–40 s landscape video,
(3) a text file renamed to `fake.png`. Close other tabs. Record at 1440×900 or larger.

## 0:00 – 0:20 · What it is
"ReelCraft turns a product link, an image or a video into a post that fits Instagram, TikTok or YouTube exactly —
size, codec, safe areas — and writes the hook, caption and hashtags."
Point at the prompt box: Add Product / Add Image / Add Video, the Format menu, Blur | Crop | Pad, Tone, Generate.

## 0:20 – 1:20 · Product URL → Instagram 4:5
1. **Add Product** → paste the product page → **Add link** (the link is checked first; private/internal addresses
   are refused).
2. Open **Format ▾**: grouped by platform; formats that can't take this input are greyed out with the reason.
   Keep **Instagram Feed post (portrait) · 4:5**. Choose **Crop**, tone **Professional**.
3. **Generate** → the job page shows the live timeline: Queued → Downloading → Analysing → Rendering → Uploading → Done.
4. Show the 4:5 preview with the hook placed inside the safe area. Copy the caption and hashtags. **Download**.
   "Title, price and description came from the page's product data; the copy follows Instagram's rules."

## 1:20 – 2:30 · Video → TikTok 9:16 with progress
1. **Post Generator** → **Add Video** → pick the clip (upload progress bar, then "Verifying file…").
2. Format switches to **TikTok Video · 9:16** automatically. Type a hook, e.g. "Wait for the last second".
   Choose **Blur**.
3. **Generate** and watch the progress bar move during **Rendering** — it's parsed live from ffmpeg.
4. Play the result. "H.264, 30 fps, AAC audio, fast-start — checked with ffprobe before the job is marked done."
5. **Make another format** → **YouTube Video thumbnail · 16:9** → Generate: the same upload becomes a thumbnail
   from a frame, without uploading again.

## 2:30 – 3:10 · Failure handling
1. **Add Image** → choose `fake.png`: the server reads the file's real bytes and rejects it with a clear message;
   nothing is processed.
2. Explain (or show a failed job): temporary problems — network, storage, AI provider busy — retry automatically
   with backoff, up to 3 attempts; bad input fails immediately with a friendly message and a **Retry** button;
   a reaper stops anything stuck so nothing spins forever.

## 3:10 – 3:30 · My Projects
Open **My Projects**: thumbnails, status, live progress for running jobs. Private to this browser, deleted after
7 days; **Delete** removes a result and its files now.

## 3:30 – 4:30 · Architecture in 60 seconds (show the README diagram)
- The browser uploads straight to storage with a 10-minute signed link; the API only verifies the file.
- Creating a job saves it, then queues it after the database commit. Celery workers with `acks_late`, prefetch 1,
  soft/hard time limits; an idempotent claim means a redelivered task can't run a job twice.
- Retryable vs permanent errors; a beat task reaps stuck jobs every minute and cleans up after 7 days.
- One `platform_formats.json` drives API validation, the worker and the UI; every output is verified against it.
- AI copy behind an adapter: Claude, behind a feature flag, with validated JSON and one repair retry; a clearly labelled
  simulated mode when no key is set.
- Production: one `docker compose up` — Caddy HTTPS, UI, API, worker, beat, Redis, Postgres. CI on every push.
- Next: accounts and workspaces, live updates instead of polling, brand kits, direct publishing.
