"""AI copywriting provider interface: generate_copy(context) -> CopyResult."""
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import List, Optional

from pydantic import BaseModel, validator


@dataclass
class CopyRulesCtx:
    caption_max_chars: int
    hashtags_min: int
    hashtags_max: int
    title_max_chars: int = 0


@dataclass
class CopyContext:
    platform: str
    platform_name: str
    format_name: str
    tone: str
    rules: CopyRulesCtx
    media_kind: str = "image"
    title: str = ""
    description: str = ""
    price: str = ""
    currency: str = ""
    brand: str = ""
    image_description: str = ""
    file_label: str = ""
    # JPEG bytes of a downscaled frame/image, only sent when a real provider is configured.
    image_jpeg: Optional[bytes] = field(default=None, repr=False)

    @property
    def has_text(self):
        return bool(self.title or self.description)


class CopyOutput(BaseModel):
    """Validated model output. Lengths are enforced here, not trusted from the model."""

    hook: str
    caption: str
    hashtags: List[str]
    alt_text: str
    title: str = ""

    @validator("hook", "caption", "alt_text", "title", pre=True)
    def strip(cls, v):
        return (v or "").strip() if isinstance(v, str) else ""

    @validator("hook")
    def hook_present(cls, v):
        if not v:
            raise ValueError("hook must not be empty")
        return v[:120]

    @validator("caption")
    def caption_present(cls, v):
        if not v:
            raise ValueError("caption must not be empty")
        return v

    @validator("hashtags", pre=True)
    def normalise_tags(cls, v):
        if isinstance(v, str):
            v = v.replace(",", " ").split()
        tags, seen = [], set()
        for tag in v or []:
            clean = re.sub(r"[^\w]", "", str(tag).lstrip("#"), flags=re.UNICODE)
            if clean and clean.lower() not in seen:
                seen.add(clean.lower())
                tags.append("#" + clean[:40])
        return tags


@dataclass
class CopyResult:
    hook: str
    caption: str
    hashtags: List[str]
    alt_text: str
    title: str
    provider: str
    simulated: bool


def apply_rules(output: CopyOutput, rules: CopyRulesCtx, provider: str, simulated: bool) -> CopyResult:
    caption = output.caption
    if len(caption) > rules.caption_max_chars:
        caption = caption[: rules.caption_max_chars - 1].rsplit(" ", 1)[0] + "…"
    title = output.title
    if rules.title_max_chars:
        title = (title or output.hook)[: rules.title_max_chars]
    else:
        title = ""
    return CopyResult(
        hook=output.hook, caption=caption, hashtags=output.hashtags[: rules.hashtags_max],
        alt_text=output.alt_text[:500], title=title, provider=provider, simulated=simulated,
    )


class ProviderUnavailable(Exception):
    """Configuration problems (bad key, model refusal...): the caller falls back to simulated copy."""


class AIProvider(ABC):
    name = "base"
    simulated = False

    @abstractmethod
    def generate_copy(self, context: CopyContext) -> CopyResult:
        ...

    def describe_image(self, context: CopyContext) -> str:
        return ""
