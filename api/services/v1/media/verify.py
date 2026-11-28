"""
Output verification: the rendered file is checked against the platform's format rules
before a job is marked succeeded. Returns a list of human-readable problems (empty = OK).
"""
import os
import struct
from typing import List, Optional

from PIL import Image

from api.services.v1.media.probe import ProbeError, probe_video


def top_level_boxes(path: str, limit: int = 64) -> List[str]:
    """ISO-BMFF top-level box types, in file order."""
    boxes = []
    size_total = os.path.getsize(path)
    with open(path, "rb") as fh:
        offset = 0
        while offset < size_total and len(boxes) < limit:
            fh.seek(offset)
            header = fh.read(8)
            if len(header) < 8:
                break
            size, box_type = struct.unpack(">I4s", header)
            if size == 1:
                size = struct.unpack(">Q", fh.read(8))[0]
            elif size == 0:
                size = size_total - offset
            boxes.append(box_type.decode("latin-1"))
            if size < 8:
                break
            offset += size
    return boxes


def has_faststart(path: str) -> bool:
    boxes = top_level_boxes(path)
    return "moov" in boxes and "mdat" in boxes and boxes.index("moov") < boxes.index("mdat")


def verify_image(path: str, width: int, height: int, max_bytes: Optional[int] = None) -> List[str]:
    problems = []
    try:
        with Image.open(path) as img:
            if img.format != "JPEG":
                problems.append(f"format is {img.format}, expected JPEG")
            if img.size != (width, height):
                problems.append(f"size is {img.size[0]}x{img.size[1]}, expected {width}x{height}")
            if img.mode != "RGB":
                problems.append(f"colour mode is {img.mode}, expected RGB")
    except Exception as exc:
        return [f"unreadable image: {type(exc).__name__}"]
    if max_bytes and os.path.getsize(path) > max_bytes:
        problems.append("file is larger than the platform limit")
    return problems


def verify_video(path: str, width: int, height: int, max_duration_s: float, fps: int = 30,
                 max_bytes: Optional[int] = None) -> List[str]:
    try:
        info = probe_video(path)
    except ProbeError as exc:
        return [f"unreadable video: {exc}"]
    problems = []
    if (info.width, info.height) != (width, height):
        problems.append(f"size is {info.width}x{info.height}, expected {width}x{height}")
    if info.video_codec != "h264":
        problems.append(f"video codec is {info.video_codec}, expected h264")
    if info.pix_fmt != "yuv420p":
        problems.append(f"pixel format is {info.pix_fmt}, expected yuv420p")
    if abs(info.fps - fps) > 0.5:
        problems.append(f"frame rate is {info.fps}, expected {fps}")
    if info.duration_s > max_duration_s + 0.5:
        problems.append(f"duration {info.duration_s:.1f}s exceeds {max_duration_s}s")
    if not info.has_audio or info.audio_codec != "aac":
        problems.append("audio track must be AAC")
    if not has_faststart(path):
        problems.append("moov atom is not at the start (+faststart missing)")
    if max_bytes and os.path.getsize(path) > max_bytes:
        problems.append("file is larger than the platform limit")
    return problems
