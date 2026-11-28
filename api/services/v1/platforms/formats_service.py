"""
Loads platform_formats.json (the single source of truth for output formats), validates it
with pydantic at startup and answers format questions for the rest of the app.
Adding a platform or format is a config change, not a code change.
"""
import json
import threading
from pathlib import Path
from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, root_validator, validator

CONFIG_PATH = Path(__file__).resolve().parents[3] / "config" / "v1" / "platform_formats" / "platform_formats.json"

InputKind = Literal["image", "video", "url"]


class VideoCodec(BaseModel):
    video: Literal["h264"]
    audio: Literal["aac"]
    audio_bitrate: str
    fps: int
    pix_fmt: Literal["yuv420p"]
    faststart: bool


class ImageRules(BaseModel):
    format: Literal["jpeg"]
    quality: int


class SafeArea(BaseModel):
    top: float = 0.05
    bottom: float = 0.05
    left: float = 0.05
    right: float = 0.05

    @validator("*")
    def fraction(cls, v):
        if not 0 <= v < 0.5:
            raise ValueError("safe area values are fractions in [0, 0.5)")
        return v


class CopyRules(BaseModel):
    caption_max_chars: int
    hashtags_min: int
    hashtags_max: int
    title_max_chars: int = 0


class FormatSpec(BaseModel):
    key: str
    name: str
    width: int
    height: int
    aspect_ratio: str
    output_type: Literal["image", "video", "both"]
    allowed_input_kinds: List[InputKind]
    max_duration_s: Optional[int]
    max_file_size_mb: int
    safe_area: SafeArea = SafeArea()
    recommended: bool = False

    @validator("width", "height")
    def even_dimensions(cls, v):
        # H.264 with yuv420p requires even dimensions.
        if v <= 0 or v % 2:
            raise ValueError("dimensions must be positive and even")
        return v

    @root_validator(skip_on_failure=True)
    def consistent(cls, values):
        a, b = (int(x) for x in values["aspect_ratio"].split(":"))
        if abs(values["width"] / values["height"] - a / b) > 0.01:
            raise ValueError(f"{values['key']}: aspect_ratio does not match width/height")
        if values["output_type"] in ("video", "both") and not values.get("max_duration_s"):
            raise ValueError(f"{values['key']}: video formats need max_duration_s")
        return values


class PlatformSpec(BaseModel):
    key: str
    name: str
    copy_rules: CopyRules
    formats: List[FormatSpec]


class Defaults(BaseModel):
    video_codec: VideoCodec
    image: ImageRules


class FormatsConfig(BaseModel):
    version: int
    defaults: Defaults
    platforms: List[PlatformSpec]

    @root_validator(skip_on_failure=True)
    def unique_keys(cls, values):
        seen = set()
        for p in values["platforms"]:
            if p.key in seen:
                raise ValueError(f"duplicate platform {p.key}")
            seen.add(p.key)
            fkeys = [f.key for f in p.formats]
            if len(fkeys) != len(set(fkeys)):
                raise ValueError(f"duplicate format key in {p.key}")
        return values


class FormatsService:
    _config: Optional[FormatsConfig] = None
    _index: Dict[str, Dict[str, FormatSpec]] = {}
    _lock = threading.Lock()

    @classmethod
    def load(cls, path: Path = CONFIG_PATH) -> FormatsConfig:
        with cls._lock:
            data = json.loads(Path(path).read_text())
            config = FormatsConfig(**data)
            cls._config = config
            cls._index = {p.key: {f.key: f for f in p.formats} for p in config.platforms}
            return config

    @classmethod
    def config(cls) -> FormatsConfig:
        if cls._config is None:
            cls.load()
        return cls._config

    @classmethod
    def get_platform(cls, platform: str) -> Optional[PlatformSpec]:
        return next((p for p in cls.config().platforms if p.key == platform), None)

    @classmethod
    def get_format(cls, platform: str, format_key: str) -> Optional[FormatSpec]:
        cls.config()
        return cls._index.get(platform, {}).get(format_key)

    @classmethod
    def as_public_dict(cls):
        cfg = cls.config()
        return {
            "version": cfg.version,
            "defaults": cfg.defaults.dict(),
            "platforms": [p.dict() for p in cfg.platforms],
        }
