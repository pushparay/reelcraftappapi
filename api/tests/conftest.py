import os
import subprocess
import uuid

import pytest
from PIL import Image, ImageDraw
from rest_framework.test import APIClient

from api.adapters.v1.storage import get_storage
from api.services.v1.media.binaries import ffmpeg_bin

CLIENT_A = "11111111-1111-4111-8111-111111111111"
CLIENT_B = "22222222-2222-4222-8222-222222222222"


@pytest.fixture
def api():
    return APIClient()


@pytest.fixture
def client_a(api):
    api.credentials(HTTP_X_CLIENT_ID=CLIENT_A)
    return api


@pytest.fixture
def client_b():
    c = APIClient()
    c.credentials(HTTP_X_CLIENT_ID=CLIENT_B)
    return c


def make_image(path, size=(1600, 900), color="skyblue", fmt=None):
    img = Image.new("RGB", size, color)
    draw = ImageDraw.Draw(img)
    w, h = size
    draw.ellipse((int(w * 0.7), int(h * 0.3), int(w * 0.9), int(h * 0.7)), fill="red")
    img.save(path, fmt)
    return path


def make_video(path, size="640x360", duration=3, audio=True, rate=25):
    cmd = [ffmpeg_bin(), "-y", "-loglevel", "error", "-f", "lavfi",
           "-i", f"testsrc=size={size}:rate={rate}:duration={duration}"]
    if audio:
        cmd += ["-f", "lavfi", "-i", f"sine=frequency=440:duration={duration}", "-c:a", "aac", "-shortest"]
    cmd += ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", path]
    subprocess.run(cmd, check=True)
    return path


@pytest.fixture
def image_file(tmp_path):
    return make_image(str(tmp_path / "in.png"))


@pytest.fixture
def video_file(tmp_path):
    return make_video(str(tmp_path / "in.mp4"))


def upload_asset(client, path, mime):
    """Run the real browser flow: upload_url -> PUT to the signed URL -> complete."""
    size = os.path.getsize(path)
    res = client.post("/api/v1/assets/upload_url/", {"mime_type": mime, "size_bytes": size}, format="json")
    assert res.status_code == 201, res.json()
    data = res.json()["response_data"]
    # The LocalStorage signed URL is served by our own view; emulate the PUT through the test client.
    upload_url = data["upload"]["url"].split("http://localhost:8000", 1)[1]
    with open(path, "rb") as fh:
        put = APIClient().generic("PUT", upload_url, fh.read(), content_type=mime)
    assert put.status_code == 200, put.content
    return data["asset"]["id"], client.post(f"/api/v1/assets/{data['asset']['id']}/complete/")


@pytest.fixture
def run_on_commit(django_capture_on_commit_callbacks):
    """Execute transaction.on_commit callbacks (job dispatch) immediately in tests."""
    return lambda: django_capture_on_commit_callbacks(execute=True)


@pytest.fixture
def storage():
    return get_storage()


def new_key():
    return str(uuid.uuid4())
