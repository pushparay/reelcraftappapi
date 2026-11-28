"""
Video rendering with ffmpeg, always invoked with an argument list (never shell=True).

- crop / pad / blurred-background filtergraphs to the exact target size
- trimmed to the platform's max duration, 30fps, H.264 High yuv420p, AAC 128k stereo,
  -movflags +faststart (a silent track is added when the source has no audio)
- optional hook overlay with drawtext: the text is written to a file and passed with
  textfile= and expansion=none, so user/AI text is never parsed by the filtergraph
- progress parsed from `-progress pipe:1`; ffmpeg is killed on cancellation, timeout or
  when the Celery soft time limit fires (finally block)
"""
import logging
import os
import re
import subprocess
import tempfile
import time
from dataclasses import dataclass
from typing import Callable, List, Optional

from api.services.v1.media.binaries import ffmpeg_bin
from api.services.v1.media.probe import VideoInfo
from api.services.v1.media.text_layout import layout_overlay

logger = logging.getLogger(__name__)

_SAFE_PATH = re.compile(r"^[A-Za-z0-9_./\- ]+$")


class FfmpegError(Exception):
    def __init__(self, message, stderr_tail=""):
        self.stderr_tail = stderr_tail
        super().__init__(message)


class FfmpegCancelled(Exception):
    pass


@dataclass
class VideoTarget:
    width: int
    height: int
    max_duration_s: float
    fps: int = 30
    audio_bitrate: str = "128k"


def filter_path(path: str) -> str:
    """Quote a file path for use as a filtergraph option value."""
    if not _SAFE_PATH.match(path):
        raise ValueError("unsafe characters in filter path")
    # Inside single quotes only ':' and '\' need care for the option parser.
    return "'" + path.replace("\\", "/").replace(":", r"\:") + "'"


def _even(value: int) -> int:
    return max(2, value - value % 2)


def fit_filter(width: int, height: int, mode: str, pad_color: str = "#111111") -> str:
    """Filter chain from [0:v] to [fit] producing exactly width x height."""
    if mode == "crop":
        return (f"[0:v]scale={width}:{height}:force_original_aspect_ratio=increase,"
                f"crop={width}:{height},setsar=1[fit]")
    if mode == "pad":
        color = "0x" + pad_color.lstrip("#")
        return (f"[0:v]scale={width}:{height}:force_original_aspect_ratio=decrease:force_divisible_by=2,"
                f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color={color},setsar=1[fit]")
    bw, bh = _even(width // 8), _even(height // 8)
    return (f"[0:v]split=2[bgsrc][fgsrc];"
            f"[bgsrc]scale={bw}:{bh}:force_original_aspect_ratio=increase,crop={bw}:{bh},"
            f"gblur=sigma=4,scale={width}:{height},eq=brightness=-0.09[bg];"
            f"[fgsrc]scale={width}:{height}:force_original_aspect_ratio=decrease:force_divisible_by=2[fg];"
            f"[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1[fit]")


def drawtext_filters(text: str, width: int, height: int, safe, font_path: str, workdir: str) -> List[str]:
    """One drawtext per line (centred with x=), each reading its own text file."""
    if not text or not text.strip():
        return []
    layout = layout_overlay(text, width, height, safe, font_path)
    filters = []
    border = max(1, layout.font_size // 18)
    box_pad = max(6, layout.padding // 2)
    for index, line in enumerate(layout.lines):
        text_file = os.path.join(workdir, f"overlay_{index}.txt")
        with open(text_file, "w", encoding="utf-8") as fh:
            fh.write(line)
        y = layout.box_y + index * layout.line_height
        filters.append(
            "drawtext="
            f"fontfile={filter_path(font_path)}:textfile={filter_path(text_file)}:expansion=none:"
            f"fontsize={layout.font_size}:fontcolor=white:borderw={border}:bordercolor=black@0.8:"
            f"box=1:boxcolor=black@0.55:boxborderw={box_pad}:"
            f"x={layout.center_x}-text_w/2:y={y}"
        )
    return filters


def build_render_command(src: str, out: str, info: VideoInfo, target: VideoTarget, fit_mode: str,
                         pad_color: str, overlay_filters: List[str]) -> List[str]:
    duration = min(info.duration_s, target.max_duration_s)
    chain = [fit_filter(target.width, target.height, fit_mode, pad_color)]
    post = [f"fps={target.fps}"] + overlay_filters + ["format=yuv420p"]
    chain.append("[fit]" + ",".join(post) + "[vout]")
    graph = ";".join(chain)

    cmd = [ffmpeg_bin(), "-hide_banner", "-nostdin", "-y", "-loglevel", "error", "-i", src]
    if not info.has_audio:
        cmd += ["-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100"]
    cmd += ["-filter_complex", graph, "-map", "[vout]", "-map", "0:a:0" if info.has_audio else "1:a:0"]
    cmd += [
        "-t", f"{duration:.3f}",
        "-r", str(target.fps),
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
        "-profile:v", "high", "-level:v", "4.1", "-pix_fmt", "yuv420p",
        "-maxrate", "12M", "-bufsize", "24M",
        "-c:a", "aac", "-b:a", target.audio_bitrate, "-ac", "2", "-ar", "44100",
        "-movflags", "+faststart",
        "-map_metadata", "-1",
        "-progress", "pipe:1", "-nostats",
        out,
    ]
    return cmd


def run_ffmpeg(cmd: List[str], expected_duration_s: float,
               on_progress: Optional[Callable[[float], None]] = None,
               should_cancel: Optional[Callable[[], bool]] = None,
               timeout_s: Optional[float] = None, check_every_s: float = 1.5) -> None:
    """Run ffmpeg, report progress (0..1) from -progress output, kill it on cancel/timeout/errors."""
    started = time.monotonic()
    last_check = 0.0
    with tempfile.TemporaryFile() as stderr_file:
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=stderr_file, stdin=subprocess.DEVNULL)
        try:
            for raw in proc.stdout:
                line = raw.decode("utf-8", errors="ignore").strip()
                if line.startswith("out_time_us=") or line.startswith("out_time_ms="):
                    value = line.split("=", 1)[1]
                    if value.isdigit() and expected_duration_s > 0 and on_progress:
                        seconds = int(value) / 1_000_000  # both fields are microseconds in practice
                        on_progress(min(1.0, seconds / expected_duration_s))
                now = time.monotonic()
                if timeout_s and now - started > timeout_s:
                    raise FfmpegError("ffmpeg timed out")
                if should_cancel and now - last_check >= check_every_s:
                    last_check = now
                    if should_cancel():
                        raise FfmpegCancelled()
            proc.wait(timeout=30)
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
        if proc.returncode != 0:
            stderr_file.seek(0)
            tail = stderr_file.read()[-2000:].decode("utf-8", errors="ignore")
            logger.warning("ffmpeg failed rc=%s: %s", proc.returncode, tail.strip()[-500:])
            raise FfmpegError(f"ffmpeg exited with {proc.returncode}", tail)


def extract_frame(src: str, out: str, at_s: float, timeout_s: float = 30) -> None:
    cmd = [ffmpeg_bin(), "-hide_banner", "-nostdin", "-y", "-loglevel", "error",
           "-ss", f"{max(0.0, at_s):.3f}", "-i", src, "-frames:v", "1", "-q:v", "2", out]
    proc = subprocess.run(cmd, capture_output=True, timeout=timeout_s, check=False)
    if proc.returncode != 0 or not os.path.exists(out):
        # Very short clips: retry from the first frame.
        cmd[cmd.index("-ss") + 1] = "0"
        proc = subprocess.run(cmd, capture_output=True, timeout=timeout_s, check=False)
        if proc.returncode != 0 or not os.path.exists(out):
            raise FfmpegError("could not extract a frame", proc.stderr[-500:].decode("utf-8", errors="ignore"))


def poster_time(duration_s: float) -> float:
    return min(max(0.5, duration_s * 0.1), max(0.0, duration_s - 0.1))
