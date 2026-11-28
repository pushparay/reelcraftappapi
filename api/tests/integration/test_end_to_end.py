"""Whole flow with the worker in eager mode: upload -> job -> pipeline -> verified output."""
import os
from unittest import mock

import pytest
from PIL import Image
from rest_framework.test import APIClient

from api.adapters.v1.web_fetch.importer import ImportResult
from api.adapters.v1.web_fetch.link_probe import LinkInfo
from api.services.v1.media.verify import verify_image, verify_video
from api.tests.conftest import make_image, upload_asset

pytestmark = pytest.mark.django_db(transaction=True)


def _fetch(url, dest):
    path = url.split("http://localhost:8000", 1)[1]
    res = APIClient().get(path)
    assert res.status_code == 200
    with open(dest, "wb") as fh:
        fh.write(b"".join(res.streaming_content))
    return dest


def _create(client, asset_id, platform, fmt, **options):
    return client.post("/api/v1/jobs/", {"asset_id": asset_id, "platform": platform, "format_key": fmt,
                                         "options": options}, format="json")


def test_image_to_instagram_portrait(client_a, image_file, tmp_path):
    asset_id, _ = upload_asset(client_a, image_file, "image/png")
    res = _create(client_a, asset_id, "instagram", "feed_portrait", fit_mode="crop", tone="professional")
    assert res.status_code == 201
    job = client_a.get(f"/api/v1/jobs/{res.json()['response_data']['id']}/").json()["response_data"]
    assert job["status"] == "succeeded", job["error_message"]
    assert job["progress"] == 100 and job["output_mime"] == "image/jpeg"
    stages = [e["stage"] for e in job["events"]]
    for stage in ("downloading", "analysing", "rendering", "uploading", "done"):
        assert stage in stages
    assert job["copy"]["simulated"] is True and job["copy"]["provider"] == "simulated"
    out = _fetch(job["output_url"], str(tmp_path / "out.jpg"))
    assert verify_image(out, 1080, 1350) == []
    assert job["download_url"] != job["output_url"]

    regen = client_a.post(f"/api/v1/jobs/{job['id']}/regenerate_copy/", {"tone": "luxury"}, format="json")
    assert regen.status_code == 200 and regen.json()["response_data"]["options"]["tone"] == "luxury"


def test_video_to_tiktok_and_youtube_thumbnail(client_a, video_file, tmp_path):
    asset_id, complete = upload_asset(client_a, video_file, "video/mp4")
    assert complete.json()["response_data"]["duration_s"] == pytest.approx(3, abs=0.2)

    job = client_a.get(f"/api/v1/jobs/{_create(client_a, asset_id, 'tiktok', 'video').json()['response_data']['id']}/")
    job = job.json()["response_data"]
    assert job["status"] == "succeeded", job["error_message"]
    out = _fetch(job["output_url"], str(tmp_path / "out.mp4"))
    assert verify_video(out, 1080, 1920, 600) == []
    assert job["thumbnail_url"]

    # Same asset, another format: a video becomes a YouTube thumbnail image.
    res = _create(client_a, asset_id, "youtube", "thumbnail", caption_overlay=False)
    thumb = client_a.get(f"/api/v1/jobs/{res.json()['response_data']['id']}/").json()["response_data"]
    assert thumb["status"] == "succeeded" and thumb["output_mime"] == "image/jpeg"


def test_url_import_flow(client_a, tmp_path):
    product_img = make_image(str(tmp_path / "product.jpg"), size=(1200, 1200), fmt="JPEG")

    def fake_import(url, workdir, limits=None):
        dest = os.path.join(workdir, "download.bin")
        Image.open(product_img).save(dest, "JPEG")
        return ImportResult(kind="image", path=dest, mime_type="image/jpeg", size_bytes=os.path.getsize(dest),
                            metadata={"title": "Trail Runner 2", "description": "Light shoe", "price": "89",
                                      "currency": "USD", "page_url": url})

    page = LinkInfo(kind="page", final_url="https://shop.example.com/p/1", content_type="text/html")
    with mock.patch("api.services.v1.assets.asset_service.validate_url"), \
            mock.patch("api.services.v1.assets.asset_service.probe_link", return_value=page):
        res = client_a.post("/api/v1/assets/from_url/", {"url": "https://shop.example.com/p/1"}, format="json")
    asset_id = res.json()["response_data"]["id"]
    with mock.patch("api.services.v1.jobs.pipeline.import_url", side_effect=fake_import):
        res = _create(client_a, asset_id, "instagram", "feed_portrait")
    job = client_a.get(f"/api/v1/jobs/{res.json()['response_data']['id']}/").json()["response_data"]
    assert job["status"] == "succeeded", job["error_message"]
    assert "Trail Runner 2" in job["copy"]["caption"]
    assert job["asset"]["metadata"]["resolved_kind"] == "image"


def test_unsupported_input_fails_with_friendly_error(client_a, tmp_path):
    """Image uploaded, then forced into a video-only path at processing time -> permanent failure."""
    img = make_image(str(tmp_path / "a.png"))
    asset_id, _ = upload_asset(client_a, img, "image/png")
    with mock.patch("api.services.v1.jobs.job_service.format_compatibility", return_value=None):
        res = _create(client_a, asset_id, "youtube", "shorts")
    job = client_a.get(f"/api/v1/jobs/{res.json()['response_data']['id']}/").json()["response_data"]
    assert job["status"] == "failed" and job["error_code"] == "FORMAT_NOT_ALLOWED"
    assert "needs a video" in job["error_message"]
    retry = client_a.post(f"/api/v1/jobs/{job['id']}/retry/")
    assert retry.status_code == 200


def test_delete_removes_output_files(client_a, image_file, storage):
    asset_id, _ = upload_asset(client_a, image_file, "image/png")
    job_id = _create(client_a, asset_id, "instagram", "feed_square").json()["response_data"]["id"]
    from api.models import GenerationJob

    job = GenerationJob.objects.get(id=job_id)
    assert job.status == "succeeded" and storage.object_size(job.output_key)
    assert client_a.delete(f"/api/v1/jobs/{job_id}/").status_code == 200
    assert storage.object_size(job.output_key) is None
    assert storage.object_size(job.thumbnail_key) is None


def test_direct_video_link_to_tiktok(client_a, video_file, tmp_path):
    """A link to an .mp4 file is imported as a video and rendered as a verified 9:16 TikTok video."""
    import shutil

    def fake_import(url, workdir, limits=None):
        dest = os.path.join(workdir, "download.bin")
        shutil.copyfile(video_file, dest)
        return ImportResult(kind="video", path=dest, mime_type="video/mp4", size_bytes=os.path.getsize(dest),
                            metadata={"media_url": url})

    link = LinkInfo(kind="video", final_url="https://cdn.example.com/clip.mp4", content_type="video/mp4")
    with mock.patch("api.services.v1.assets.asset_service.validate_url"), \
            mock.patch("api.services.v1.assets.asset_service.probe_link", return_value=link):
        asset_id = client_a.post("/api/v1/assets/from_url/", {"url": "https://cdn.example.com/clip.mp4"},
                                 format="json").json()["response_data"]["id"]
    with mock.patch("api.services.v1.jobs.pipeline.import_url", side_effect=fake_import):
        res = _create(client_a, asset_id, "tiktok", "video")
    job = client_a.get(f"/api/v1/jobs/{res.json()['response_data']['id']}/").json()["response_data"]
    assert job["status"] == "succeeded", job["error_message"]
    assert job["output_mime"] == "video/mp4"
    out = _fetch(job["output_url"], str(tmp_path / "out.mp4"))
    assert verify_video(out, 1080, 1920, 600) == []
