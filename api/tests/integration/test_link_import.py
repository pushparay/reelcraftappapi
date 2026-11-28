"""Adding a link: video-platform pages are refused; direct image/video links unlock the right formats."""
from unittest import mock

import pytest

from api.adapters.v1.web_fetch import link_probe
from api.adapters.v1.web_fetch.fetcher import FetchResult
from api.adapters.v1.web_fetch.link_probe import LinkInfo, probe_link, video_platform
from api.helpers.v1.exceptions import ErrorCodes, PermanentError

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize("url,name", [
    ("https://www.youtube.com/shorts/CZujMYUg1io", "YouTube"),
    ("https://youtu.be/dQw4w9WgXcQ", "YouTube"),
    ("https://m.youtube.com/watch?v=x", "YouTube"),
    ("https://www.tiktok.com/@user/video/1", "TikTok"),
    ("https://vm.tiktok.com/abc/", "TikTok"),
    ("https://www.instagram.com/reel/abc/", "Instagram"),
    ("https://vimeo.com/123", "Vimeo"),
    ("https://fb.watch/abc/", "Facebook"),
])
def test_video_platforms_are_recognised(url, name):
    assert video_platform(url) == name


@pytest.mark.parametrize("url", [
    "https://shop.example.com/p/1", "https://notyoutube.com/x", "https://cdn.example.com/a.mp4",
])
def test_other_hosts_are_not_video_platforms(url):
    assert video_platform(url) is None


def test_youtube_link_is_refused_with_guidance(client_a):
    res = client_a.post("/api/v1/assets/from_url/", {"url": "https://www.youtube.com/shorts/CZujMYUg1io"},
                        format="json")
    assert res.status_code == 400
    assert res.json()["meta"]["error_code"] == "VIDEO_PLATFORM_URL"
    assert "Add Video" in res.json()["response_message"]


def test_redirect_onto_a_video_platform_is_refused():
    landed = FetchResult(final_url="https://www.youtube.com/watch?v=x", content_type="text/html")
    with mock.patch.object(link_probe, "peek", return_value=landed):
        with pytest.raises(PermanentError) as exc:
            probe_link("https://short.example.com/abc")
    assert exc.value.error_code == ErrorCodes.VIDEO_PLATFORM_URL


@pytest.mark.parametrize("content_type,kind", [
    ("video/mp4", "video"), ("image/jpeg", "image"), ("text/html; charset=utf-8", "page"),
])
def test_probe_classifies_links(content_type, kind):
    with mock.patch.object(link_probe, "peek", return_value=FetchResult("https://x.example.com/a", content_type)):
        assert probe_link("https://x.example.com/a").kind == kind


def test_probe_rejects_other_content():
    with mock.patch.object(link_probe, "peek", return_value=FetchResult("https://x.example.com/a", "application/pdf")):
        with pytest.raises(PermanentError):
            probe_link("https://x.example.com/a")


def _add_link(client, kind, content_type):
    info = LinkInfo(kind=kind, final_url="https://cdn.example.com/file", content_type=content_type)
    with mock.patch("api.services.v1.assets.asset_service.validate_url"), \
            mock.patch("api.services.v1.assets.asset_service.probe_link", return_value=info):
        res = client.post("/api/v1/assets/from_url/", {"url": "https://cdn.example.com/file"}, format="json")
    assert res.status_code == 201, res.json()
    return res.json()["response_data"]


def _create(client, asset_id, platform, fmt):
    with mock.patch("api.services.v1.jobs.dispatch.enqueue"):
        return client.post("/api/v1/jobs/", {"asset_id": asset_id, "platform": platform, "format_key": fmt},
                           format="json")


def test_direct_video_link_unlocks_video_formats(client_a):
    asset = _add_link(client_a, "video", "video/mp4")
    assert asset["metadata"]["link_kind"] == "video" and asset["mime_type"] == "video/mp4"
    assert _create(client_a, asset["id"], "tiktok", "video").status_code == 201
    assert _create(client_a, asset["id"], "youtube", "shorts").status_code == 201


def test_product_page_link_cannot_use_video_only_formats(client_a):
    asset = _add_link(client_a, "page", "text/html")
    res = _create(client_a, asset["id"], "tiktok", "video")
    assert res.status_code == 400 and res.json()["meta"]["error_code"] == "FORMAT_NOT_ALLOWED"
    assert _create(client_a, asset["id"], "instagram", "feed_portrait").status_code == 201


def test_unreachable_link_gives_a_clear_error(client_a):
    from api.helpers.v1.exceptions import RetryableError

    with mock.patch("api.services.v1.assets.asset_service.validate_url"), \
            mock.patch("api.services.v1.assets.asset_service.probe_link", side_effect=RetryableError("down")):
        res = client_a.post("/api/v1/assets/from_url/", {"url": "https://down.example.com/"}, format="json")
    assert res.status_code == 400 and res.json()["meta"]["error_code"] == "URL_FETCH_FAILED"
