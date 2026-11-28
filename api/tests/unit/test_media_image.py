from django.conf import settings
from PIL import Image

from api.services.v1.media import image as im
from api.services.v1.media.text_layout import layout_overlay
from api.services.v1.media.verify import verify_image
from api.tests.conftest import make_image


def test_fit_modes_produce_exact_size(tmp_path):
    src = im.load_normalized(make_image(str(tmp_path / "a.png")))
    for mode in ("crop", "pad", "blur"):
        out = im.fit_image(src, 1080, 1350, mode, "#ff0000")
        assert out.size == (1080, 1350) and out.mode == "RGB"


def test_pad_uses_brand_colour(tmp_path):
    src = im.load_normalized(make_image(str(tmp_path / "a.png"), size=(1600, 900)))
    out = im.fit_image(src, 1080, 1920, "pad", "#00ff00")
    assert out.getpixel((540, 5)) == (0, 255, 0)


def test_smart_crop_centres_on_detail():
    img = Image.new("RGB", (2000, 1000), "white")
    for x in range(1500, 1900, 20):  # busy stripes on the right side
        img.paste((0, 0, 0), (x, 0, x + 10, 1000))
    left, top, right, bottom = im.smart_crop_box(img, 1080, 1920)
    assert bottom - top == 1000
    assert left > 1000  # moved towards the detailed region instead of the centre


def test_exif_orientation_is_applied(tmp_path):
    path = str(tmp_path / "rot.jpg")
    img = Image.new("RGB", (400, 200), "blue")
    exif = img.getexif()
    exif[0x0112] = 6  # rotate 90 CW on display
    img.save(path, exif=exif)
    assert im.load_normalized(path).size == (200, 400)


def test_rgba_is_flattened(tmp_path):
    path = str(tmp_path / "t.png")
    Image.new("RGBA", (300, 300), (255, 0, 0, 0)).save(path)
    assert im.load_normalized(path).mode == "RGB"


def test_overlay_stays_inside_safe_area():
    safe = im.SafeArea(top=0.14, bottom=0.22, left=0.06, right=0.14)
    layout = layout_overlay("This is a very long hook line that definitely needs to wrap onto several lines "
                            "and should be truncated eventually because it is far too long", 1080, 1920, safe,
                            settings.FONT_PATH)
    assert 1 <= len(layout.lines) <= 3
    assert layout.box_y >= 1920 * 0.14
    assert layout.box_x - layout.padding >= 1080 * 0.06 - 1
    assert layout.box_x + layout.box_w + layout.padding <= 1080 * (1 - 0.14) + 1


def test_render_image_outputs_verified_jpeg(tmp_path):
    src = make_image(str(tmp_path / "a.png"))
    out, thumb = str(tmp_path / "o.jpg"), str(tmp_path / "t.jpg")
    meta = im.render_image(src, out, thumb, 1280, 720, "crop", overlay_text="Hello 'world': 100% %{pts}",
                           safe_area=im.SafeArea(), font_path=settings.FONT_PATH, max_bytes=2 * 1024 * 1024)
    assert meta["quality"] == 90
    assert verify_image(out, 1280, 720, 2 * 1024 * 1024) == []
    assert max(Image.open(thumb).size) <= 480


def test_save_jpeg_steps_quality_down_for_size_cap(tmp_path):
    noisy = Image.effect_noise((1080, 1080), 100).convert("RGB")
    q = im.save_jpeg(noisy, str(tmp_path / "n.jpg"), quality=90, max_bytes=150_000)
    assert q < 90


def test_verify_image_reports_wrong_size(tmp_path):
    path = str(tmp_path / "x.jpg")
    Image.new("RGB", (100, 100)).save(path, "JPEG")
    assert any("expected 1080x1080" in p for p in verify_image(path, 1080, 1080))
