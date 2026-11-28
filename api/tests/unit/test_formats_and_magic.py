import json

import pytest
from pydantic import ValidationError

from api.services.v1.media.magic import mime_matches, sniff_mime
from api.services.v1.platforms.formats_service import CONFIG_PATH, FormatsService


def test_config_loads_and_indexes():
    cfg = FormatsService.load()
    assert {p.key for p in cfg.platforms} == {"instagram", "tiktok", "youtube"}
    reel = FormatsService.get_format("instagram", "story_reel")
    assert (reel.width, reel.height, reel.max_duration_s) == (1080, 1920, 90)
    thumb = FormatsService.get_format("youtube", "thumbnail")
    assert thumb.output_type == "image" and thumb.aspect_ratio == "16:9"
    assert FormatsService.get_format("youtube", "nope") is None


def test_invalid_config_is_rejected(tmp_path):
    data = json.loads(CONFIG_PATH.read_text())
    data["platforms"][0]["formats"][0]["height"] = 1351  # odd and wrong ratio
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(data))
    with pytest.raises(ValidationError):
        FormatsService.load(bad)
    FormatsService.load()  # restore


@pytest.mark.parametrize("head,expected", [
    (b"\xff\xd8\xff\xe0" + b"\0" * 20, "image/jpeg"),
    (b"\x89PNG\r\n\x1a\n" + b"\0" * 20, "image/png"),
    (b"RIFF\0\0\0\0WEBPVP8 " + b"\0" * 10, "image/webp"),
    (b"\0\0\0\x20ftypisom" + b"\0" * 20, "video/mp4"),
    (b"\0\0\0\x14ftypqt  " + b"\0" * 20, "video/quicktime"),
    (b"\x1a\x45\xdf\xa3" + b"\0" * 20, "video/webm"),
    (b"<html><body>" + b"\0" * 20, None),
    (b"\0\0\0\x20ftypheic" + b"\0" * 20, None),
])
def test_sniff_mime(head, expected):
    assert sniff_mime(head) == expected


def test_mime_matches_mp4_mov_family():
    assert mime_matches("video/mp4", "video/quicktime")
    assert not mime_matches("image/png", "image/jpeg")
    assert not mime_matches("image/png", None)
