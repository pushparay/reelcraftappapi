"""
Copy step: builds the AI context from the asset (scraped title/description, probe facts),
optionally describes the image with a vision model (real providers only), calls the provider
and stores hook/caption/hashtags/alt_text + which provider produced them on the job.
"""
import io
import logging

from django.conf import settings
from PIL import Image

from api.adapters.v1.ai import CopyContext, CopyRulesCtx, ProviderUnavailable, get_provider
from api.adapters.v1.ai.simulated import SimulatedProvider
from api.helpers.v1.exceptions import RetryableError, ServiceUnavailableException
from api.services.v1.platforms.formats_service import FormatsService

logger = logging.getLogger(__name__)


def _jpeg_preview(path, max_side=1024):
    try:
        with Image.open(path) as img:
            img = img.convert("RGB")
            img.thumbnail((max_side, max_side))
            buf = io.BytesIO()
            img.save(buf, "JPEG", quality=80)
            return buf.getvalue()
    except Exception:
        return None


class CopyService:
    @staticmethod
    def build_context(job, media_kind="image", preview_path=None) -> CopyContext:
        platform = FormatsService.get_platform(job.platform)
        fmt = FormatsService.get_format(job.platform, job.format_key)
        meta = job.asset.metadata or {}
        rules = platform.copy_rules
        return CopyContext(
            platform=job.platform,
            platform_name=platform.name,
            format_name=fmt.name if fmt else job.format_key,
            tone=job.options.get("tone", "fun"),
            rules=CopyRulesCtx(rules.caption_max_chars, rules.hashtags_min, rules.hashtags_max, rules.title_max_chars),
            media_kind=media_kind,
            title=meta.get("title", ""),
            description=meta.get("description", ""),
            price=meta.get("price", ""),
            currency=meta.get("currency", ""),
            brand=meta.get("brand", ""),
            image_description=meta.get("image_description", ""),
            file_label=meta.get("original_name", ""),
            image_jpeg=_jpeg_preview(preview_path) if preview_path else None,
        )

    @classmethod
    def _run(cls, job, ctx, allow_fallback_on_retryable):
        provider = get_provider()
        try:
            if not provider.simulated and not ctx.has_text and not ctx.image_description and ctx.image_jpeg:
                ctx.image_description = provider.describe_image(ctx)
                if ctx.image_description:
                    job.asset.metadata = {**job.asset.metadata, "image_description": ctx.image_description}
                    job.asset.save(update_fields=["metadata", "updated_at"])
            return provider.generate_copy(ctx)
        except ProviderUnavailable as exc:
            logger.warning("AI provider unavailable, using simulated copy: %s", exc)
            result = SimulatedProvider().generate_copy(ctx)
            result.provider = f"simulated (fallback from {provider.name})"
            return result
        except RetryableError:
            if not allow_fallback_on_retryable:
                raise
            logger.warning("AI provider still failing on the last attempt; using simulated copy")
            result = SimulatedProvider().generate_copy(ctx)
            result.provider = f"simulated (fallback from {provider.name})"
            return result

    @staticmethod
    def _save(job, result):
        job.hook = result.hook
        job.caption = result.caption
        job.hashtags = result.hashtags
        job.alt_text = result.alt_text
        job.title = result.title
        job.ai_provider = result.provider
        job.ai_simulated = result.simulated
        job.save(update_fields=["hook", "caption", "hashtags", "alt_text", "title", "ai_provider",
                                "ai_simulated", "updated_at"])

    @classmethod
    def generate_for_job(cls, job, media_kind, preview_path=None):
        """Pipeline step. Retryable provider errors bubble up so the job retries, except on the last attempt."""
        ctx = cls.build_context(job, media_kind, preview_path)
        last_attempt = job.attempts >= settings.JOB_MAX_ATTEMPTS
        result = cls._run(job, ctx, allow_fallback_on_retryable=last_attempt)
        cls._save(job, result)
        return result

    @classmethod
    def regenerate(cls, job):
        """Synchronous re-run of only the copy step (POST /jobs/{id}/regenerate_copy/)."""
        kind = job.asset.metadata.get("resolved_kind") or ("video" if job.asset.kind == "video" else "image")
        ctx = cls.build_context(job, kind)
        try:
            result = cls._run(job, ctx, allow_fallback_on_retryable=False)
        except RetryableError as exc:
            raise ServiceUnavailableException(exc.user_message, error_code=exc.error_code)
        cls._save(job, result)
        return result
