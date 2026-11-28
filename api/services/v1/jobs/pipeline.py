"""
Processing pipeline for one job:  download -> analyse (probe + AI copy) -> render -> verify -> upload.

Runs inside the Celery task after the job was claimed. Checks for cancellation between stages
(and continuously during ffmpeg). Raises RetryableError / PermanentError / JobCancelled; the task
maps those onto job state. Temp files live in a per-job directory that is always removed.
"""
import errno
import logging
import os
import shutil
import time
from pathlib import Path

from django.conf import settings
from PIL import UnidentifiedImageError

from api.adapters.v1.storage import get_storage
from api.adapters.v1.web_fetch import import_url
from api.constants.enums import AssetKind, JobStage, JobStatus
from api.helpers.v1.exceptions import ErrorCodes, JobCancelled, PermanentError, RetryableError
from api.models import GenerationJob
from api.services.v1.common.storage_keys import output_key, source_key, thumbnail_key
from api.services.v1.common import features
from api.services.v1.copy.copy_service import CopyService
from api.services.v1.jobs import job_state
from api.services.v1.media import image as image_media
from api.services.v1.media import video as video_media
from api.services.v1.media.probe import ProbeError, probe_image, probe_video
from api.services.v1.media.verify import verify_image, verify_video
from api.services.v1.platforms.formats_service import FormatsService

logger = logging.getLogger(__name__)

TRANSIENT_ERRNOS = {errno.ENOSPC, errno.EIO, errno.EAGAIN, errno.EMFILE, errno.ENFILE}

# Progress budget per stage (percent).
P_DOWNLOAD, P_ANALYSE, P_COPY, P_RENDER_START, P_RENDER_END, P_UPLOAD = 5, 15, 25, 35, 85, 90


def workdir_for(job_id) -> Path:
    path = Path(settings.JOB_TEMP_DIR) / str(job_id)
    if path.exists():
        shutil.rmtree(path, ignore_errors=True)
    path.mkdir(parents=True, exist_ok=True)
    return path


class Pipeline:
    def __init__(self, job: GenerationJob):
        self.job = job
        self.storage = get_storage()
        self.fmt = FormatsService.get_format(job.platform, job.format_key)
        self.codec = FormatsService.config().defaults.video_codec
        self.image_rules = FormatsService.config().defaults.image
        if not self.fmt:
            raise PermanentError("This format is no longer available.", error_code="UNKNOWN_FORMAT")
        self.workdir = workdir_for(job.id)
        self.started = time.monotonic()

    # --- helpers -----------------------------------------------------------------------
    def stage(self, stage, progress, message=""):
        job_state.set_stage(self.job.id, stage, progress, message)
        logger.info("stage %s", stage, extra={"stage": stage})

    def check_cancel(self):
        job_state.ensure_active(self.job.id)

    def path(self, name):
        return str(self.workdir / name)

    # --- stages ------------------------------------------------------------------------
    def download(self):
        self.stage(JobStage.DOWNLOADING, P_DOWNLOAD, "Fetching your media")
        asset = self.job.asset
        if asset.kind == AssetKind.URL and not asset.storage_key:
            result = import_url(asset.source_url, str(self.workdir))
            key = source_key(asset.client_id, asset.id, result.mime_type)
            # Keep the fetched media so retries and "another format" don't refetch the page.
            self.storage.upload_file(result.path, key, result.mime_type)
            asset.storage_key = key
            asset.mime_type = result.mime_type
            asset.size_bytes = result.size_bytes
            asset.metadata = {**asset.metadata, **result.metadata, "resolved_kind": result.kind}
            asset.save()
            return result.path, result.kind
        if not asset.storage_key:
            raise PermanentError("The source file is missing.", error_code=ErrorCodes.STORAGE)
        ext = asset.storage_key.rsplit(".", 1)[-1]
        local = self.path(f"source.{ext}")
        self.storage.download_file(asset.storage_key, local)
        kind = asset.metadata.get("resolved_kind") if asset.kind == AssetKind.URL else asset.kind
        return local, kind

    def analyse(self, src, kind):
        self.stage(JobStage.ANALYSING, P_ANALYSE, "Analysing the content")
        fmt = self.fmt
        if fmt.output_type == "video" and kind != "video":
            raise PermanentError(f"{fmt.name} needs a video, but the source is an image.",
                                 error_code=ErrorCodes.FORMAT_MISMATCH)
        output_kind = "video" if (fmt.output_type == "video" or (fmt.output_type == "both" and kind == "video")) \
            else "image"
        info = None
        preview = src
        if kind == "video":
            try:
                info = probe_video(src)
            except ProbeError:
                raise PermanentError("The video is corrupt or uses an unsupported codec.",
                                     error_code=ErrorCodes.CORRUPT_MEDIA)
            if info.duration_s < 0.5:
                raise PermanentError("The video is too short.", error_code="VIDEO_TOO_SHORT")
            # Frame for the vision model and for video -> image formats.
            preview = self.path("frame.jpg")
            try:
                video_media.extract_frame(src, preview, video_media.poster_time(info.duration_s))
            except video_media.FfmpegError:
                raise PermanentError("Couldn't read frames from this video.", error_code=ErrorCodes.CORRUPT_MEDIA)
        else:
            try:
                probe_image(src)
            except ProbeError:
                raise PermanentError("The image is corrupt or unreadable.", error_code=ErrorCodes.CORRUPT_MEDIA)

        self.check_cancel()
        if features.ai_copy_enabled():
            CopyService.generate_for_job(self.job, kind, preview_path=preview)
        job_state.set_progress(self.job.id, P_COPY)
        return output_kind, info, preview

    def overlay_text(self):
        opts = self.job.options
        if not opts.get("caption_overlay", True):
            return ""
        return (opts.get("overlay_text") or self.job.hook or "").strip()

    def render(self, src, kind, output_kind, info, preview):
        self.stage(JobStage.RENDERING, P_RENDER_START, "Rendering your post")
        fmt, opts = self.fmt, self.job.options
        safe = image_media.SafeArea(**fmt.safe_area.dict())
        max_bytes = fmt.max_file_size_mb * 1024 * 1024
        thumb = self.path("thumb.jpg")
        if output_kind == "image":
            out = self.path("output.jpg")
            source = preview if kind == "video" else src
            meta = image_media.render_image(
                source, out, thumb, fmt.width, fmt.height, opts.get("fit_mode", "blur"),
                opts.get("pad_color", "#111111"), self.overlay_text(), safe, settings.FONT_PATH,
                quality=self.image_rules.quality, max_bytes=max_bytes,
            )
            job_state.set_progress(self.job.id, P_RENDER_END)
            return out, thumb, "image/jpeg", meta

        out = self.path("output.mp4")
        target = video_media.VideoTarget(fmt.width, fmt.height, fmt.max_duration_s, self.codec.fps,
                                         self.codec.audio_bitrate)
        overlay = video_media.drawtext_filters(self.overlay_text(), fmt.width, fmt.height, safe,
                                               settings.FONT_PATH, str(self.workdir))
        cmd = video_media.build_render_command(src, out, info, target, opts.get("fit_mode", "blur"),
                                               opts.get("pad_color", "#111111"), overlay)
        duration = min(info.duration_s, fmt.max_duration_s)
        span = P_RENDER_END - P_RENDER_START
        last = {"value": -1}

        def on_progress(fraction):
            value = P_RENDER_START + int(span * fraction)
            if value != last["value"]:
                last["value"] = value
                job_state.set_progress(self.job.id, value)

        hard_limit = settings.JOB_TIME_LIMITS["video"]["hard"]
        try:
            video_media.run_ffmpeg(cmd, duration, on_progress=on_progress,
                                   should_cancel=lambda: not self._still_processing(), timeout_s=hard_limit)
        except video_media.FfmpegCancelled:
            raise JobCancelled()
        except video_media.FfmpegError as exc:
            raise PermanentError("We couldn't render this video. Try a different file.",
                                 error_code=ErrorCodes.RENDER_FAILED, internal=exc.stderr_tail[-300:])
        # Poster frame thumbnail from the rendered output.
        poster = self.path("poster.jpg")
        video_media.extract_frame(out, poster, video_media.poster_time(duration))
        image_media.make_thumbnail(image_media.load_normalized(poster), thumb)
        meta = {"width": fmt.width, "height": fmt.height, "duration_s": round(duration, 2),
                "trimmed": info.duration_s > fmt.max_duration_s + 0.05, "source_duration_s": info.duration_s,
                "fit_mode": opts.get("fit_mode", "blur")}
        return out, thumb, "video/mp4", meta

    def _still_processing(self):
        return GenerationJob.objects.filter(id=self.job.id, status=JobStatus.PROCESSING).exists()

    def verify(self, out, output_kind):
        fmt = self.fmt
        max_bytes = fmt.max_file_size_mb * 1024 * 1024
        if output_kind == "image":
            problems = verify_image(out, fmt.width, fmt.height, max_bytes)
        else:
            problems = verify_video(out, fmt.width, fmt.height, fmt.max_duration_s, self.codec.fps, max_bytes)
        if problems:
            logger.error("output verification failed: %s", "; ".join(problems))
            raise PermanentError("The rendered file didn't pass quality checks.",
                                 error_code=ErrorCodes.OUTPUT_INVALID, internal="; ".join(problems))

    def upload(self, out, thumb, mime):
        self.stage(JobStage.UPLOADING, P_UPLOAD, "Saving your post")
        ext = "jpg" if mime == "image/jpeg" else "mp4"
        out_key = output_key(self.job.client_id, self.job.id, ext)
        thumb_key = thumbnail_key(self.job.client_id, self.job.id)
        self.storage.upload_file(out, out_key, mime)
        self.storage.upload_file(thumb, thumb_key, "image/jpeg")
        return out_key, thumb_key

    # --- orchestration -----------------------------------------------------------------
    def run(self):
        try:
            src, kind = self.download()
            if kind not in ("image", "video"):
                raise PermanentError("Unsupported media.", error_code=ErrorCodes.UNSUPPORTED_MEDIA)
            self.check_cancel()
            output_kind, info, preview = self.analyse(src, kind)
            self.check_cancel()
            out, thumb, mime, meta = self.render(src, kind, output_kind, info, preview)
            self.check_cancel()
            self.verify(out, output_kind)
            meta["size_bytes"] = os.path.getsize(out)
            out_key, thumb_key = self.upload(out, thumb, mime)
            meta["processing_ms"] = int((time.monotonic() - self.started) * 1000)
            try:
                job_state.transition(self.job.id, JobStatus.SUCCEEDED, message="Your post is ready",
                                     output_key=out_key, thumbnail_key=thumb_key, output_mime=mime, output_meta=meta)
            except job_state.InvalidTransition:
                # Cancelled during upload: drop the files we just wrote.
                self.storage.delete(out_key)
                self.storage.delete(thumb_key)
                raise JobCancelled()
            logger.info("job succeeded", extra={"duration_ms": meta["processing_ms"]})
        except MemoryError:
            raise PermanentError("The file is too large to process.", error_code=ErrorCodes.TOO_LARGE)
        except UnidentifiedImageError:
            raise PermanentError("The image is corrupt or unreadable.", error_code=ErrorCodes.CORRUPT_MEDIA)
        except OSError as exc:
            # Only disk-level problems are worth retrying; anything else is a bug and must not loop.
            if exc.errno in TRANSIENT_ERRNOS:
                raise RetryableError("A temporary file system error occurred.", internal=type(exc).__name__)
            raise
        finally:
            shutil.rmtree(self.workdir, ignore_errors=True)


def run_pipeline(job):
    Pipeline(job).run()
