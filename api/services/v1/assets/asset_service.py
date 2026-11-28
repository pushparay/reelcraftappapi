import logging
import os
import re
import tempfile

from django.conf import settings

from api.adapters.v1.storage import get_storage
from api.adapters.v1.web_fetch.link_probe import probe_link
from api.adapters.v1.web_fetch.ssrf import UrlBlocked, validate_url
from api.constants.enums import AssetKind, AssetStatus
from api.constants.media import MIME_KIND
from api.helpers.v1.exceptions import (
    ConflictException,
    ErrorCodes,
    NotFoundException,
    PermanentError,
    RetryableError,
    ValidationException,
)
from api.models import Asset
from api.services.v1.common.storage_keys import source_key
from api.services.v1.media.magic import mime_matches, sniff_mime
from api.services.v1.media.probe import ProbeError, probe_image, probe_video

logger = logging.getLogger(__name__)

_SAFE_NAME = re.compile(r"[^A-Za-z0-9._ -]+")


def _display_name(name):
    if not name:
        return ""
    return _SAFE_NAME.sub("", os.path.basename(name))[:120]


def _human_mb(num_bytes):
    return f"{num_bytes / (1024 * 1024):.0f}MB"


class AssetService:
    @staticmethod
    def get_for_client(client_id, asset_id) -> Asset:
        asset = Asset.objects.filter(id=asset_id, client_id=client_id).first()
        if not asset:
            raise NotFoundException("Asset not found.")
        return asset

    @staticmethod
    def create_upload(client_id, req):
        kind = MIME_KIND[req.mime_type]
        limit = settings.UPLOAD_LIMITS[kind]["max_bytes"]
        if req.size_bytes > limit:
            raise ValidationException(
                f"{kind.capitalize()} files must be {_human_mb(limit)} or smaller.", error_code=ErrorCodes.TOO_LARGE
            )
        asset = Asset(
            client_id=client_id,
            kind=kind,
            mime_type=req.mime_type,
            size_bytes=req.size_bytes,
            status=AssetStatus.PENDING,
            metadata={"original_name": _display_name(req.file_name)},
        )
        asset.storage_key = source_key(client_id, asset.id, req.mime_type)
        upload = get_storage().create_upload_url(
            asset.storage_key, req.mime_type, limit, settings.PRESIGNED_UPLOAD_EXPIRY_S
        )
        asset.save()
        return asset, upload

    @classmethod
    def complete_upload(cls, client_id, asset_id) -> Asset:
        asset = cls.get_for_client(client_id, asset_id)
        if asset.status == AssetStatus.READY:
            return asset  # idempotent
        if asset.status != AssetStatus.PENDING or asset.kind == AssetKind.URL:
            raise ConflictException("This asset can't be completed.")
        storage = get_storage()
        size = storage.object_size(asset.storage_key)
        if size is None:
            raise ValidationException("Upload not found. Please upload the file first.", error_code="UPLOAD_MISSING")
        try:
            cls._verify_object(asset, size, storage)
        except ValidationException:
            asset.status = AssetStatus.FAILED
            asset.save(update_fields=["status", "updated_at"])
            storage.delete(asset.storage_key)
            raise
        asset.status = AssetStatus.READY
        asset.save()
        return asset

    @staticmethod
    def _verify_object(asset, size, storage):
        limit = settings.UPLOAD_LIMITS[asset.kind]["max_bytes"]
        if size > limit:
            raise ValidationException(f"File is larger than {_human_mb(limit)}.", error_code=ErrorCodes.TOO_LARGE)
        if size != asset.size_bytes:
            raise ValidationException("Uploaded file size doesn't match the declared size.", error_code="SIZE_MISMATCH")

        detected = sniff_mime(storage.read_head(asset.storage_key, 64))
        if not mime_matches(asset.mime_type, detected):
            raise ValidationException(
                "The file content doesn't match its type. Use a real JPEG, PNG, WebP, MP4, MOV or WebM file.",
                error_code=ErrorCodes.UNSUPPORTED_MEDIA,
            )

        if asset.kind == AssetKind.IMAGE:
            with tempfile.TemporaryDirectory() as tmp:
                path = os.path.join(tmp, "probe")
                storage.download_file(asset.storage_key, path)
                try:
                    info = probe_image(path)
                except ProbeError:
                    raise ValidationException("The image is corrupt or unreadable.",
                                              error_code=ErrorCodes.CORRUPT_MEDIA)
            if min(info.width, info.height) < 200:
                raise ValidationException("Image is too small (minimum 200px on each side).",
                                          error_code="IMAGE_TOO_SMALL")
            if info.width * info.height > 60_000_000:
                raise ValidationException("Image resolution is too high (max 60 megapixels).",
                                          error_code=ErrorCodes.TOO_LARGE)
            asset.width, asset.height = info.width, info.height
            asset.metadata = {**asset.metadata, "probe": {"format": info.format, "mode": info.mode}}
        else:
            try:
                info = probe_video(storage.probe_target(asset.storage_key))
            except ProbeError:
                raise ValidationException("The video is corrupt or uses an unsupported codec.",
                                          error_code=ErrorCodes.CORRUPT_MEDIA)
            if info.duration_s < 1:
                raise ValidationException("Video is too short (minimum 1 second).", error_code="VIDEO_TOO_SHORT")
            if info.duration_s > settings.MAX_INPUT_VIDEO_DURATION_S:
                raise ValidationException(
                    f"Video is too long (max {settings.MAX_INPUT_VIDEO_DURATION_S // 60} minutes).",
                    error_code=ErrorCodes.TOO_LONG,
                )
            width, height = info.display_size
            asset.width, asset.height, asset.duration_s = width, height, info.duration_s
            asset.metadata = {**asset.metadata, "probe": {
                "video_codec": info.video_codec, "fps": info.fps, "has_audio": info.has_audio,
                "rotation": info.rotation,
            }}

    @staticmethod
    def create_from_url(client_id, req) -> Asset:
        """
        Check the link now (safety + what it points to) so the UI can offer the right formats.
        The page itself is downloaded later by the worker.
        """
        url = str(req.url)
        try:
            validate_url(url)
            link = probe_link(url)
        except UrlBlocked as exc:
            raise ValidationException(str(exc), error_code=ErrorCodes.URL_BLOCKED)
        except PermanentError as exc:
            raise ValidationException(exc.user_message, error_code=exc.error_code)
        except RetryableError:
            raise ValidationException("We couldn't reach that link. Check it and try again.",
                                      error_code=ErrorCodes.URL_FETCH_FAILED)
        return Asset.objects.create(
            client_id=client_id,
            kind=AssetKind.URL,
            status=AssetStatus.READY,
            source_url=url,
            mime_type=link.content_type.split(";")[0].strip()[:100] if link.kind != "page" else "",
            metadata={"link_kind": link.kind},
        )
