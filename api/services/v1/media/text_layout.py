"""
Shared text layout for image overlays and ffmpeg drawtext: wraps the hook into at most
three lines that fit inside the platform safe area (keeps text out of the TikTok/Reels UI).
"""
from dataclasses import dataclass, field
from typing import List

from PIL import ImageFont

MAX_LINES = 3


@dataclass
class OverlayLayout:
    font: object
    font_size: int
    lines: List[str]
    line_widths: List[int]
    line_xs: List[int]
    line_height: int
    box_x: int
    box_y: int
    box_w: int
    box_h: int
    padding: int
    center_x: int
    extra: dict = field(default_factory=dict)


def _wrap(text, font, max_width):
    words = text.split()
    lines, current = [], ""
    for word in words:
        candidate = f"{current} {word}".strip()
        if font.getlength(candidate) <= max_width or not current:
            current = candidate
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def _truncate(line, font, max_width):
    while line and font.getlength(line + "…") > max_width:
        line = line[:-1].rstrip()
    return line + "…"


def clean_text(text: str, limit: int = 140) -> str:
    # Drop control characters; keep the text short enough for a hook.
    text = "".join(ch for ch in text if ch.isprintable())
    return " ".join(text.split())[:limit]


def layout_overlay(text, width, height, safe, font_path) -> OverlayLayout:
    text = clean_text(text)
    padding = max(12, round(min(width, height) * 0.025))
    left, right = round(width * safe.left), round(width * (1 - safe.right))
    max_text_w = (right - left) - 2 * padding
    size = max(24, round(min(width, height) * 0.066))
    min_size = max(18, round(min(width, height) * 0.035))

    while True:
        font = ImageFont.truetype(font_path, size)
        lines = _wrap(text, font, max_text_w)
        if len(lines) <= MAX_LINES or size <= min_size:
            break
        size -= 2
    if len(lines) > MAX_LINES:
        lines = lines[:MAX_LINES]
        lines[-1] = _truncate(lines[-1], font, max_text_w)
    lines = [ln if font.getlength(ln) <= max_text_w else _truncate(ln, font, max_text_w) for ln in lines]

    ascent, descent = font.getmetrics()
    line_height = round((ascent + descent) * 1.12)
    widths = [round(font.getlength(ln)) for ln in lines]
    box_w = max(widths) if widths else 0
    box_h = line_height * len(lines)
    center_x = (left + right) // 2
    box_x = center_x - box_w // 2
    box_y = round(height * safe.top) + padding + round(height * 0.02)
    xs = [center_x - w // 2 for w in widths]
    return OverlayLayout(font=font, font_size=size, lines=lines, line_widths=widths, line_xs=xs,
                         line_height=line_height, box_x=box_x, box_y=box_y, box_w=box_w, box_h=box_h,
                         padding=padding, center_x=center_x)
