import uuid
from unittest import mock

import pytest

from api.models import GenerationJob
from api.tests.conftest import upload_asset

pytestmark = pytest.mark.django_db


@pytest.fixture
def no_dispatch():
    with mock.patch("api.services.v1.jobs.dispatch.enqueue") as enqueue:
        yield enqueue


@pytest.fixture
def image_asset(client_a, image_file):
    asset_id, _ = upload_asset(client_a, image_file, "image/png")
    return asset_id


def create(client, asset_id, platform="instagram", fmt="feed_portrait", key=None, **options):
    headers = {"HTTP_IDEMPOTENCY_KEY": key} if key else {}
    return client.post("/api/v1/jobs/", {"asset_id": asset_id, "platform": platform, "format_key": fmt,
                                         "options": options}, format="json", **headers)


def test_create_job_saves_queued_row(client_a, image_asset, no_dispatch):
    res = create(client_a, image_asset, fit_mode="pad", tone="luxury")
    assert res.status_code == 201
    data = res.json()["response_data"]
    assert data["status"] == "queued" and data["options"]["fit_mode"] == "pad"
    assert data["events"][0]["message"] == "Job created"
    no_dispatch.assert_called_once()


@pytest.mark.parametrize("platform,fmt,code", [
    ("tiktok", "video", "FORMAT_NOT_ALLOWED"),        # image into a video-only format
    ("youtube", "shorts", "FORMAT_NOT_ALLOWED"),
    ("instagram", "nope", "UNKNOWN_FORMAT"),
])
def test_format_must_fit_the_input(client_a, image_asset, no_dispatch, platform, fmt, code):
    res = create(client_a, image_asset, platform, fmt)
    assert res.status_code == 400 and res.json()["meta"]["error_code"] == code


def test_invalid_options_rejected(client_a, image_asset, no_dispatch):
    res = create(client_a, image_asset, fit_mode="stretch")
    assert res.status_code == 400
    res = create(client_a, image_asset, pad_color="red")
    assert res.status_code == 400


def test_idempotency_key_returns_same_job(client_a, image_asset, no_dispatch):
    key = str(uuid.uuid4())
    first = create(client_a, image_asset, key=key)
    second = create(client_a, image_asset, key=key)
    assert first.status_code == 201 and second.status_code == 200
    assert first.json()["response_data"]["id"] == second.json()["response_data"]["id"]
    assert second.json()["meta"]["idempotent_replay"] is True
    assert GenerationJob.objects.count() == 1
    conflict = create(client_a, image_asset, platform="youtube", fmt="thumbnail", key=key)
    assert conflict.status_code == 409


def test_jobs_scoped_by_client(client_a, client_b, image_asset, no_dispatch):
    job_id = create(client_a, image_asset).json()["response_data"]["id"]
    assert client_b.get(f"/api/v1/jobs/{job_id}/").status_code == 404
    assert client_b.post(f"/api/v1/jobs/{job_id}/cancel/").status_code == 404
    assert client_b.get("/api/v1/jobs/").json()["response_data"] == []
    # client B can't use client A's asset either
    assert create(client_b, image_asset).status_code == 404


def test_history_pagination(client_a, image_asset, no_dispatch, settings):
    settings.MAX_CONCURRENT_JOBS_PER_CLIENT = 100
    for _ in range(5):
        create(client_a, image_asset)
    res = client_a.get("/api/v1/jobs/?page=2&page_size=2").json()
    assert len(res["response_data"]) == 2
    assert res["meta"]["pagination"] == {"page": 2, "page_size": 2, "total": 5, "total_pages": 3}
    assert client_a.get("/api/v1/jobs/?page_size=500").status_code == 400


def test_max_concurrent_jobs(client_a, image_asset, no_dispatch, settings):
    settings.MAX_CONCURRENT_JOBS_PER_CLIENT = 2
    create(client_a, image_asset)
    create(client_a, image_asset)
    res = create(client_a, image_asset)
    assert res.status_code == 429 and res.json()["meta"]["error_code"] == "TOO_MANY_ACTIVE_JOBS"


def test_cancel_and_retry_rules(client_a, image_asset, no_dispatch):
    job_id = create(client_a, image_asset).json()["response_data"]["id"]
    assert client_a.post(f"/api/v1/jobs/{job_id}/retry/").status_code == 409  # not failed
    res = client_a.post(f"/api/v1/jobs/{job_id}/cancel/")
    assert res.json()["response_data"]["status"] == "cancelled"
    assert client_a.post(f"/api/v1/jobs/{job_id}/cancel/").status_code == 409


def test_job_create_throttle(client_a, image_asset, no_dispatch, settings):
    from django.core.cache import cache

    cache.clear()
    settings.MAX_CONCURRENT_JOBS_PER_CLIENT = 100
    rates = dict(settings.REST_FRAMEWORK["DEFAULT_THROTTLE_RATES"], job_create_client="2/hour")
    with mock.patch("rest_framework.throttling.SimpleRateThrottle.THROTTLE_RATES", rates):
        assert create(client_a, image_asset).status_code == 201
        assert create(client_a, image_asset).status_code == 201
        res = create(client_a, image_asset)
    assert res.status_code == 429 and res.json()["meta"]["error_code"] == "TOO_MANY_REQUESTS"
    cache.clear()


def test_delete_job_rules_and_scoping(client_a, client_b, image_asset, no_dispatch):
    job_id = create(client_a, image_asset).json()["response_data"]["id"]
    res = client_a.delete(f"/api/v1/jobs/{job_id}/")
    assert res.status_code == 409 and res.json()["meta"]["error_code"] == "JOB_ACTIVE"
    client_a.post(f"/api/v1/jobs/{job_id}/cancel/")
    assert client_b.delete(f"/api/v1/jobs/{job_id}/").status_code == 404
    assert client_a.delete(f"/api/v1/jobs/{job_id}/").status_code == 200
    assert client_a.get(f"/api/v1/jobs/{job_id}/").status_code == 404
