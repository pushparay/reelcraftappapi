"""Locate ffmpeg/ffprobe: explicit setting > PATH > the pip `static-ffmpeg` bundle (dev)."""
import os
import shutil
from functools import lru_cache


@lru_cache(maxsize=None)
def _find(name, override_env):
    override = os.getenv(override_env, "")
    if not override:
        try:
            from django.conf import settings

            override = getattr(settings, override_env, "") or ""
        except Exception:  # pragma: no cover - outside Django
            override = ""
    if override:
        return override
    found = shutil.which(name)
    if found:
        return found
    try:
        import static_ffmpeg  # optional dev dependency

        static_ffmpeg.add_paths(weak=True)
        found = shutil.which(name)
    except Exception:
        found = None
    if not found:
        raise RuntimeError(f"{name} not found. Install ffmpeg or set {override_env}.")
    return found


def ffmpeg_bin():
    return _find("ffmpeg", "FFMPEG_BIN")


def ffprobe_bin():
    return _find("ffprobe", "FFPROBE_BIN")
