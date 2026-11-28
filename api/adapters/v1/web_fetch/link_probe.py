"""
Classify a link when the user adds it, so the UI can offer the right formats straight away:

  image  - a direct image file (…/shoe.jpg)          -> image formats
  video  - a direct video file (…/clip.mp4)          -> video formats (Reels, TikTok, Shorts)
  page   - a web page; the worker extracts its product image and details later

Pages on video platforms (YouTube, TikTok, Instagram, Vimeo, Facebook) are refused with a clear
message: their videos are not plain files, and downloading them would break those platforms' terms.
"""
from dataclasses import dataclass
from typing import Optional
from urllib.parse import urlsplit

from django.conf import settings

from api.adapters.v1.web_fetch.fetcher import FetchLimits, classify, peek
from api.helpers.v1.exceptions import ErrorCodes, PermanentError

# host suffix -> display name
VIDEO_PLATFORMS = {
    "youtube.com": "YouTube",
    "youtu.be": "YouTube",
    "youtube-nocookie.com": "YouTube",
    "tiktok.com": "TikTok",
    "instagram.com": "Instagram",
    "vimeo.com": "Vimeo",
    "facebook.com": "Facebook",
    "fb.watch": "Facebook",
}


@dataclass
class LinkInfo:
    kind: str  # image | video | page
    final_url: str
    content_type: str


def video_platform(url: str) -> Optional[str]:
    host = (urlsplit(url).hostname or "").lower().rstrip(".")
    for suffix, name in VIDEO_PLATFORMS.items():
        if host == suffix or host.endswith("." + suffix):
            return name
    return None


def ensure_not_video_platform(url: str) -> None:
    name = video_platform(url)
    if name:
        raise PermanentError(
            f"Videos can't be imported from {name}. Download your clip and use Add Video instead.",
            error_code=ErrorCodes.VIDEO_PLATFORM_URL,
        )


def probe_link(url: str, limits: Optional[FetchLimits] = None) -> LinkInfo:
    ensure_not_video_platform(url)
    # Same identity as the worker's download (so a site that lets us probe also lets us fetch),
    # with a shorter total timeout because the user is waiting.
    limits = limits or FetchLimits(connect_timeout_s=5, total_timeout_s=8,
                                   user_agent=settings.WEB_FETCH["user_agent"])
    result = peek(url, limits)
    # A redirect can land on a video platform too (link shorteners).
    ensure_not_video_platform(result.final_url)
    kind = classify(result.content_type)
    if kind == "html":
        kind = "page"
    if kind not in ("image", "video", "page"):
        raise PermanentError("That link isn't a web page, image or video.", error_code=ErrorCodes.URL_NO_MEDIA)
    return LinkInfo(kind=kind, final_url=result.final_url, content_type=result.content_type)
