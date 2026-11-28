"""
URL import: turn a product page or a direct media link into a local media file + metadata.
  - direct image/video URL  -> that media type
  - HTML page               -> best image (product JSON-LD > og:image > twitter:image)
"""
import os
from dataclasses import dataclass, field

from django.conf import settings

from api.adapters.v1.web_fetch.fetcher import FetchLimits, classify, fetch
from api.adapters.v1.web_fetch.guarded_session import guarded_session
from api.adapters.v1.web_fetch.link_probe import ensure_not_video_platform
from api.adapters.v1.web_fetch.page_parser import parse_page
from api.helpers.v1.exceptions import ErrorCodes, PermanentError, RetryableError
from api.services.v1.media.magic import sniff_mime


@dataclass
class ImportResult:
    kind: str  # image | video
    path: str
    mime_type: str
    size_bytes: int
    metadata: dict = field(default_factory=dict)


def default_limits() -> FetchLimits:
    cfg = settings.WEB_FETCH
    return FetchLimits(
        connect_timeout_s=cfg["connect_timeout_s"], total_timeout_s=cfg["total_timeout_s"],
        max_redirects=cfg["max_redirects"], max_html_bytes=cfg["max_html_bytes"],
        max_image_bytes=cfg["max_image_bytes"], max_video_bytes=cfg["max_video_bytes"],
        user_agent=cfg["user_agent"],
    )


def _finish_media(path, final_url, size, metadata):
    with open(path, "rb") as fh:
        mime = sniff_mime(fh.read(64))
    if not mime:
        raise PermanentError("The linked file isn't a supported image or video.",
                             error_code=ErrorCodes.UNSUPPORTED_MEDIA)
    kind = mime.split("/")[0]
    return ImportResult(kind=kind, path=path, mime_type=mime, size_bytes=size,
                        metadata={**metadata, "media_url": final_url})


def import_url(url: str, workdir: str, limits: FetchLimits = None) -> ImportResult:
    ensure_not_video_platform(url)  # defence in depth: links saved before the add-time check
    limits = limits or default_limits()
    session = guarded_session(limits.user_agent)
    raw_path = os.path.join(workdir, "download.bin")
    first = fetch(url, limits, dest_path=raw_path, session=session,
                  allowed=lambda k: k in ("html", "image", "video"))
    kind = classify(first.content_type)
    if kind in ("image", "video"):
        return _finish_media(raw_path, first.final_url, first.size, {"page_url": url})

    with open(raw_path, "rb") as fh:
        html = fh.read().decode("utf-8", errors="replace")
    os.remove(raw_path)
    page = parse_page(html, first.final_url)
    metadata = {k: v for k, v in page.items() if k != "images"}
    metadata["page_url"] = first.final_url
    if not page["images"]:
        raise PermanentError("No product image was found on that page. Try uploading the image instead.",
                             error_code=ErrorCodes.URL_NO_MEDIA)

    last_error = None
    for image_url in page["images"]:
        try:
            result = fetch(image_url, limits, dest_path=raw_path, session=session,
                           allowed=lambda k: k in ("image", "other"))
            return _finish_media(raw_path, result.final_url, result.size, metadata)
        except (PermanentError, RetryableError) as exc:
            last_error = exc
    raise last_error
