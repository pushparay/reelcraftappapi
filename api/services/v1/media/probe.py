"""Read media facts: Pillow for images, ffprobe (argument list, never a shell) for video."""
import json
import subprocess
from dataclasses import dataclass, field
from typing import Optional

from PIL import Image, ImageOps

from api.services.v1.media.binaries import ffprobe_bin


class ProbeError(Exception):
    pass


@dataclass
class VideoInfo:
    width: int
    height: int
    duration_s: float
    video_codec: str
    pix_fmt: str = ""
    fps: float = 0.0
    rotation: int = 0
    has_audio: bool = False
    audio_codec: str = ""
    format_name: str = ""
    size_bytes: Optional[int] = None
    extra: dict = field(default_factory=dict)

    @property
    def display_size(self):
        """Width/height as displayed (phones store portrait video rotated 90 degrees)."""
        if abs(self.rotation) % 180 == 90:
            return self.height, self.width
        return self.width, self.height


def _parse_rate(rate: str) -> float:
    try:
        num, den = rate.split("/")
        return float(num) / float(den) if float(den) else 0.0
    except (ValueError, ZeroDivisionError):
        return 0.0


def probe_video(target: str, timeout: int = 30) -> VideoInfo:
    cmd = [
        ffprobe_bin(), "-v", "error", "-print_format", "json",
        "-show_format", "-show_streams", target,
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired:
        raise ProbeError("ffprobe timed out")
    if proc.returncode != 0:
        raise ProbeError("ffprobe could not read the file")
    try:
        data = json.loads(proc.stdout or b"{}")
    except json.JSONDecodeError:
        raise ProbeError("ffprobe returned invalid output")

    streams = data.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"
                  and not s.get("disposition", {}).get("attached_pic")), None)
    if not video:
        raise ProbeError("no video stream")
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    fmt = data.get("format", {})

    rotation = 0
    tags = video.get("tags", {}) or {}
    if "rotate" in tags:
        rotation = int(float(tags["rotate"]))
    for side in video.get("side_data_list", []) or []:
        if "rotation" in side:
            rotation = int(float(side["rotation"]))

    duration = fmt.get("duration") or video.get("duration") or 0
    return VideoInfo(
        width=int(video.get("width") or 0),
        height=int(video.get("height") or 0),
        duration_s=round(float(duration), 3),
        video_codec=video.get("codec_name", ""),
        pix_fmt=video.get("pix_fmt", ""),
        fps=round(_parse_rate(video.get("avg_frame_rate") or video.get("r_frame_rate") or "0/1"), 3),
        rotation=rotation,
        has_audio=audio is not None,
        audio_codec=(audio or {}).get("codec_name", ""),
        format_name=fmt.get("format_name", ""),
        size_bytes=int(fmt["size"]) if fmt.get("size") else None,
    )


@dataclass
class ImageInfo:
    width: int
    height: int
    format: str
    mode: str


def probe_image(path: str) -> ImageInfo:
    try:
        with Image.open(path) as img:
            img.verify()  # detects truncated/corrupt files
        with Image.open(path) as img:
            fmt = img.format or ""
            oriented = ImageOps.exif_transpose(img)
            return ImageInfo(width=oriented.width, height=oriented.height, format=fmt, mode=img.mode)
    except Exception as exc:  # Pillow raises many different types
        raise ProbeError(f"image could not be read: {type(exc).__name__}")
