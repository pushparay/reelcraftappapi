import os

import pytest
from django.conf import settings

from api.services.v1.media import video as vm
from api.services.v1.media.image import SafeArea
from api.services.v1.media.probe import probe_video
from api.services.v1.media.verify import has_faststart, verify_video
from api.tests.conftest import make_video


def _render(tmp_path, src, w, h, mode, max_d=90, text="", on_progress=None, should_cancel=None):
    info = probe_video(src)
    out = str(tmp_path / f"out_{mode}.mp4")
    overlay = vm.drawtext_filters(text, w, h, SafeArea(), settings.FONT_PATH, str(tmp_path))
    cmd = vm.build_render_command(src, out, info, vm.VideoTarget(w, h, max_d), mode, "#112233", overlay)
    assert all(isinstance(part, str) for part in cmd)  # argument list, never a shell string
    vm.run_ffmpeg(cmd, min(info.duration_s, max_d), on_progress=on_progress, should_cancel=should_cancel)
    return out


@pytest.mark.parametrize("mode", ["crop", "pad", "blur"])
def test_render_modes_pass_verification(tmp_path, mode):
    src = make_video(str(tmp_path / "in.mp4"), duration=2)
    out = _render(tmp_path, src, 1080, 1920, mode)
    assert verify_video(out, 1080, 1920, 90) == []


def test_trims_to_platform_max_and_reports_progress(tmp_path):
    src = make_video(str(tmp_path / "in.mp4"), duration=4)
    seen = []
    out = _render(tmp_path, src, 720, 1280, "crop", max_d=2, on_progress=seen.append)
    info = probe_video(out)
    assert info.duration_s <= 2.2
    assert seen and max(seen) <= 1.0
    assert has_faststart(out)


def test_silent_source_gets_aac_track(tmp_path):
    src = make_video(str(tmp_path / "in.mp4"), duration=2, audio=False)
    out = _render(tmp_path, src, 1080, 1080, "pad")
    info = probe_video(out)
    assert info.has_audio and info.audio_codec == "aac"


def test_drawtext_text_is_never_parsed(tmp_path):
    src = make_video(str(tmp_path / "in.mp4"), duration=1)
    nasty = "50% off: it's \"great\"; [x] %{pts} \\ ,;'"
    out = _render(tmp_path, src, 1080, 1920, "blur", text=nasty)
    assert verify_video(out, 1080, 1920, 90) == []
    written = "".join(open(os.path.join(tmp_path, f)).read() for f in os.listdir(tmp_path) if f.startswith("overlay_"))
    assert "%{pts}" in written


def test_cancel_kills_ffmpeg(tmp_path):
    src = make_video(str(tmp_path / "in.mp4"), duration=6, size="1280x720")
    with pytest.raises(vm.FfmpegCancelled):
        _render(tmp_path, src, 1080, 1920, "blur", should_cancel=lambda: True)


def test_filter_path_rejects_unsafe_paths():
    with pytest.raises(ValueError):
        vm.filter_path("/tmp/evil';drawtext=text=x")
    assert vm.filter_path("/tmp/a b/c.txt") == "'/tmp/a b/c.txt'"


def test_extract_frame(tmp_path):
    src = make_video(str(tmp_path / "in.mp4"), duration=2)
    out = str(tmp_path / "f.jpg")
    vm.extract_frame(src, out, vm.poster_time(2))
    assert os.path.getsize(out) > 0
