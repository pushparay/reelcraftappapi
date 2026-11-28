"""
Image rendering with Pillow. Pure functions: no Django imports, so they are easy to unit test.

render_image(): normalise (EXIF orientation, sRGB) -> fit to the exact target size
(smart crop | pad | blurred background) -> optional hook overlay inside the platform safe
area -> JPEG q=90 (lowered only if the platform's file size cap demands it) + thumbnail.
"""
import io
from dataclasses import dataclass
from typing import Optional, Tuple

from PIL import Image, ImageCms, ImageColor, ImageDraw, ImageFilter, ImageOps

from api.services.v1.media.text_layout import layout_overlay

Image.MAX_IMAGE_PIXELS = 80_000_000  # decompression-bomb guard

_SRGB = ImageCms.createProfile("sRGB")


@dataclass
class SafeArea:
    top: float = 0.05
    bottom: float = 0.05
    left: float = 0.05
    right: float = 0.05


def load_normalized(path: str) -> Image.Image:
    """Open, apply EXIF orientation, convert embedded colour profiles to sRGB, flatten alpha."""
    with Image.open(path) as src:
        src.load()
        img = ImageOps.exif_transpose(src)
        icc = src.info.get("icc_profile")
    if icc:
        try:
            in_profile = ImageCms.ImageCmsProfile(io.BytesIO(icc))
            mode = "RGBA" if img.mode in ("RGBA", "LA", "P") else "RGB"
            img = ImageCms.profileToProfile(img.convert(mode), in_profile, _SRGB, outputMode=mode)
        except (ImageCms.PyCMSError, OSError, ValueError):
            pass  # broken profile: fall back to treating the pixels as sRGB
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        background = Image.new("RGB", rgba.size, (255, 255, 255))
        background.paste(rgba, mask=rgba.split()[-1])
        return background
    return img.convert("RGB")


# --- fitting --------------------------------------------------------------------------
def _cover_size(src: Tuple[int, int], dst: Tuple[int, int]):
    scale = max(dst[0] / src[0], dst[1] / src[1])
    return max(dst[0], round(src[0] * scale)), max(dst[1], round(src[1] * scale))


def _contain_size(src: Tuple[int, int], dst: Tuple[int, int]):
    scale = min(dst[0] / src[0], dst[1] / src[1])
    return max(1, round(src[0] * scale)), max(1, round(src[1] * scale))


def smart_crop_box(img: Image.Image, target_w: int, target_h: int):
    """
    Crop window with the target aspect ratio, positioned over the most detailed region.
    Detail = edge energy projected onto the axis the window can slide along, with a mild
    centre bias so flat images still crop to the middle.
    """
    w, h = img.size
    target_ratio = target_w / target_h
    if abs(w / h - target_ratio) < 1e-3:
        return 0, 0, w, h
    horizontal = w / h > target_ratio  # window slides left/right
    crop_w = round(h * target_ratio) if horizontal else w
    crop_h = h if horizontal else round(w / target_ratio)

    analysis_scale = 256 / max(w, h)
    small = img.convert("L").resize((max(1, round(w * analysis_scale)), max(1, round(h * analysis_scale))))
    edges = small.filter(ImageFilter.FIND_EDGES)
    sw, sh = edges.size
    pixels = edges.load()
    if horizontal:
        profile = [sum(pixels[x, y] for y in range(sh)) for x in range(sw)]
        window = max(1, round(crop_w * analysis_scale))
    else:
        profile = [sum(pixels[x, y] for x in range(sw)) for y in range(sh)]
        window = max(1, round(crop_h * analysis_scale))
    span = len(profile) - window
    if span <= 0:
        best = 0
    else:
        running = sum(profile[:window])
        total = max(1, sum(profile))
        scores = []
        for start in range(span + 1):
            if start:
                running += profile[start + window - 1] - profile[start - 1]
            centre_bias = 1 - 0.15 * abs((start / span) - 0.5) * 2
            scores.append((running / total) * centre_bias)
        best = max(range(len(scores)), key=scores.__getitem__)
    offset = round(best / analysis_scale)
    if horizontal:
        left = min(max(0, offset), w - crop_w)
        return left, 0, left + crop_w, h
    top = min(max(0, offset), h - crop_h)
    return 0, top, w, top + crop_h


def fit_image(img: Image.Image, width: int, height: int, mode: str = "blur", pad_color: str = "#111111"):
    target = (width, height)
    if mode == "crop":
        box = smart_crop_box(img, width, height)
        return img.crop(box).resize(target, Image.LANCZOS)

    fg = img.resize(_contain_size(img.size, target), Image.LANCZOS)
    if mode == "pad":
        canvas = Image.new("RGB", target, ImageColor.getrgb(pad_color))
    else:  # blur: scaled, blurred, slightly darkened copy as the background
        cover = img.resize(_cover_size(img.size, target), Image.BILINEAR)
        left = (cover.width - width) // 2
        top = (cover.height - height) // 2
        bg = cover.crop((left, top, left + width, top + height))
        bg = bg.resize((max(1, width // 8), max(1, height // 8)), Image.BILINEAR)
        bg = bg.filter(ImageFilter.GaussianBlur(radius=6)).resize(target, Image.BILINEAR)
        canvas = Image.eval(bg, lambda v: int(v * 0.72))
    canvas.paste(fg, ((width - fg.width) // 2, (height - fg.height) // 2))
    return canvas


# --- overlay --------------------------------------------------------------------------
def draw_overlay(img: Image.Image, text: str, safe: SafeArea, font_path: str) -> Image.Image:
    """Hook text in a rounded translucent box, centred horizontally inside the safe area."""
    if not text or not text.strip():
        return img
    layout = layout_overlay(text, img.width, img.height, safe, font_path)
    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    pad = layout.padding
    draw.rounded_rectangle(
        (layout.box_x - pad, layout.box_y - pad, layout.box_x + layout.box_w + pad,
         layout.box_y + layout.box_h + pad),
        radius=pad, fill=(0, 0, 0, 150),
    )
    y = layout.box_y
    for line, x in zip(layout.lines, layout.line_xs):
        draw.text((x, y), line, font=layout.font, fill=(255, 255, 255, 255),
                  stroke_width=max(1, layout.font_size // 18), stroke_fill=(0, 0, 0, 200))
        y += layout.line_height
    return Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")


# --- output ---------------------------------------------------------------------------
def save_jpeg(img: Image.Image, path: str, quality: int = 90, max_bytes: Optional[int] = None) -> int:
    """Save as baseline sRGB JPEG; step quality down (not below 70) only if over max_bytes."""
    q = quality
    while True:
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=q, optimize=True, progressive=True, subsampling="4:2:0",
                 icc_profile=ImageCms.ImageCmsProfile(_SRGB).tobytes())
        data = buf.getvalue()
        if not max_bytes or len(data) <= max_bytes or q <= 70:
            with open(path, "wb") as fh:
                fh.write(data)
            return q
        q -= 5


def make_thumbnail(img: Image.Image, path: str, max_side: int = 480) -> None:
    thumb = img.copy()
    thumb.thumbnail((max_side, max_side), Image.LANCZOS)
    thumb.save(path, "JPEG", quality=82, optimize=True)


def render_image(src_path: str, out_path: str, thumb_path: str, width: int, height: int,
                 fit_mode: str = "blur", pad_color: str = "#111111", overlay_text: str = "",
                 safe_area: Optional[SafeArea] = None, font_path: str = "", quality: int = 90,
                 max_bytes: Optional[int] = None) -> dict:
    img = load_normalized(src_path)
    source_size = img.size
    fitted = fit_image(img, width, height, fit_mode, pad_color)
    if overlay_text:
        fitted = draw_overlay(fitted, overlay_text, safe_area or SafeArea(), font_path)
    used_quality = save_jpeg(fitted, out_path, quality, max_bytes)
    make_thumbnail(fitted, thumb_path)
    return {"width": width, "height": height, "quality": used_quality,
            "source_width": source_size[0], "source_height": source_size[1], "fit_mode": fit_mode}
