"""
Size- and time-capped HTTP GET with manual redirect handling (every hop re-validated).
Limits: max 3 redirects, 5s connect, 15s total, per-type body caps.
"""
import logging
import time
from dataclasses import dataclass
from typing import Callable, Optional
from urllib.parse import urljoin, urlsplit

import requests

from api.adapters.v1.web_fetch.guarded_session import guarded_session
from api.adapters.v1.web_fetch.ssrf import UrlBlocked, validate_url
from api.helpers.v1.exceptions import ErrorCodes, PermanentError, RetryableError

logger = logging.getLogger(__name__)


@dataclass
class FetchLimits:
    connect_timeout_s: float = 5
    total_timeout_s: float = 15
    max_redirects: int = 3
    max_html_bytes: int = 5 * 1024 * 1024
    max_image_bytes: int = 15 * 1024 * 1024
    max_video_bytes: int = 200 * 1024 * 1024
    user_agent: str = "Mozilla/5.0 (compatible; ReelCraftBot/1.0)"


@dataclass
class FetchResult:
    final_url: str
    content_type: str
    path: Optional[str] = None
    body: Optional[bytes] = None
    size: int = 0


def classify(content_type: str) -> str:
    ct = (content_type or "").split(";")[0].strip().lower()
    if ct.startswith("image/"):
        return "image"
    if ct.startswith("video/"):
        return "video"
    if ct in ("text/html", "application/xhtml+xml"):
        return "html"
    return "other"


def _host(url):
    return urlsplit(url).hostname or "?"


def _blocked(exc, url):
    return PermanentError(str(exc), error_code=ErrorCodes.URL_BLOCKED, internal=f"blocked host={_host(url)}")


def open_url(url: str, limits: FetchLimits, session: requests.Session, deadline: float):
    """
    GET `url` (streaming, body not read) following up to max_redirects, re-validating every hop.
    Returns (response, final_url); the caller must close the response. Maps failures onto the
    error taxonomy: 429/5xx/timeouts are retryable, blocked hosts and 4xx are permanent.
    """
    current = url
    for _ in range(limits.max_redirects + 1):
        try:
            validate_url(current)
        except UrlBlocked as exc:
            raise _blocked(exc, current)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise RetryableError("The website took too long to respond.", error_code=ErrorCodes.URL_FETCH_FAILED)
        try:
            resp = session.get(current, stream=True, allow_redirects=False,
                               timeout=(limits.connect_timeout_s, max(1.0, remaining)))
        except UrlBlocked as exc:
            raise _blocked(exc, current)
        except requests.Timeout:
            raise RetryableError("The website took too long to respond.", error_code=ErrorCodes.URL_FETCH_FAILED)
        except requests.RequestException as exc:
            raise RetryableError("The website could not be reached.", error_code=ErrorCodes.URL_FETCH_FAILED,
                                 internal=type(exc).__name__)

        if resp.is_redirect or resp.status_code in (301, 302, 303, 307, 308):
            location = resp.headers.get("Location")
            resp.close()
            if not location:
                raise PermanentError("The website returned a broken redirect.", error_code=ErrorCodes.URL_FETCH_FAILED)
            current = urljoin(current, location)
            continue
        if resp.status_code == 429 or resp.status_code >= 500:
            resp.close()
            raise RetryableError("The website is temporarily unavailable.",
                                 error_code=ErrorCodes.URL_FETCH_FAILED, internal=f"status={resp.status_code}")
        if resp.status_code >= 400:
            resp.close()
            raise PermanentError(f"The website returned an error ({resp.status_code}).",
                                 error_code=ErrorCodes.URL_FETCH_FAILED)
        return resp, current

    raise PermanentError("The link redirects too many times.", error_code=ErrorCodes.URL_FETCH_FAILED)


def peek(url: str, limits: FetchLimits, session: Optional[requests.Session] = None) -> FetchResult:
    """Resolve redirects and read only the response headers (content type) — no body download."""
    session = session or guarded_session(limits.user_agent)
    resp, final_url = open_url(url, limits, session, time.monotonic() + limits.total_timeout_s)
    with resp:
        return FetchResult(final_url=final_url, content_type=resp.headers.get("Content-Type", ""))


def fetch(url: str, limits: FetchLimits, dest_path: Optional[str] = None,
          allowed: Callable[[str], bool] = lambda kind: True, session: Optional[requests.Session] = None
          ) -> FetchResult:
    """
    GET `url` following up to max_redirects (each re-validated). The body is streamed with a
    cap chosen from the response content type; written to dest_path if given, else returned.
    """
    session = session or guarded_session(limits.user_agent)
    deadline = time.monotonic() + limits.total_timeout_s
    resp, final_url = open_url(url, limits, session, deadline)
    with resp:
        content_type = resp.headers.get("Content-Type", "")
        kind = classify(content_type)
        if not allowed(kind):
            raise PermanentError("The link doesn't point to a supported page, image or video.",
                                 error_code=ErrorCodes.URL_NO_MEDIA)
        cap = {"image": limits.max_image_bytes, "video": limits.max_video_bytes}.get(kind, limits.max_html_bytes)
        declared = resp.headers.get("Content-Length")
        if declared and declared.isdigit() and int(declared) > cap:
            raise PermanentError("The linked file is too large.", error_code=ErrorCodes.TOO_LARGE)
        return _read_body(resp, final_url, content_type, cap, deadline, dest_path)


def _read_body(resp, final_url, content_type, cap, deadline, dest_path):
    size = 0
    chunks = []
    fh = open(dest_path, "wb") if dest_path else None
    try:
        for chunk in resp.iter_content(chunk_size=64 * 1024):
            if time.monotonic() > deadline:
                raise RetryableError("The website took too long to respond.", error_code=ErrorCodes.URL_FETCH_FAILED)
            size += len(chunk)
            if size > cap:
                raise PermanentError("The linked file is too large.", error_code=ErrorCodes.TOO_LARGE)
            if fh:
                fh.write(chunk)
            else:
                chunks.append(chunk)
    except requests.RequestException as exc:
        raise RetryableError("The download was interrupted.", error_code=ErrorCodes.URL_FETCH_FAILED,
                             internal=type(exc).__name__)
    finally:
        if fh:
            fh.close()
    return FetchResult(final_url=final_url, content_type=content_type, path=dest_path,
                       body=None if dest_path else b"".join(chunks), size=size)
