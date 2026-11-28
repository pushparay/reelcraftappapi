"""Detect the real file type from magic bytes. Declared mime types and extensions are never trusted."""
from typing import Optional


def sniff_mime(head: bytes) -> Optional[str]:
    if len(head) < 12:
        return None
    if head[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if head[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    if head[:4] == b"\x1a\x45\xdf\xa3":
        return "video/webm"
    if head[4:8] == b"ftyp":
        brand = head[8:12]
        if brand == b"qt  ":
            return "video/quicktime"
        if brand[:3] in (b"hei", b"mif", b"avi"):  # HEIC/AVIF images: not supported
            return None
        return "video/mp4"
    if head[4:8] in (b"moov", b"mdat", b"wide", b"free"):
        return "video/quicktime"
    return None


# mp4 and mov share the ISO-BMFF container: either declaration is accepted for either.
_COMPATIBLE = {
    "video/mp4": {"video/mp4", "video/quicktime"},
    "video/quicktime": {"video/mp4", "video/quicktime"},
}


def mime_matches(declared: str, detected: Optional[str]) -> bool:
    if not detected:
        return False
    return detected in _COMPATIBLE.get(declared, {declared})
