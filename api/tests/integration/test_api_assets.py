import pytest

from api.models import Asset
from api.tests.conftest import upload_asset

pytestmark = pytest.mark.django_db


def test_missing_and_invalid_client_id(api):
    res = api.post("/api/v1/assets/upload_url/", {"mime_type": "image/png", "size_bytes": 10}, format="json")
    assert res.status_code == 400 and res.json()["meta"]["error_code"] == "CLIENT_ID_REQUIRED"
    api.credentials(HTTP_X_CLIENT_ID="not-a-uuid")
    res = api.post("/api/v1/assets/upload_url/", {"mime_type": "image/png", "size_bytes": 10}, format="json")
    assert res.json()["meta"]["error_code"] == "CLIENT_ID_INVALID"


def test_envelope_shape_and_platforms(api):
    body = api.get("/api/v1/platforms/").json()
    assert set(body) == {"response_message", "response_data", "meta"}
    assert len(body["response_data"]["platforms"]) == 3


@pytest.mark.parametrize("payload,code", [
    ({"mime_type": "image/gif", "size_bytes": 10}, "VALIDATION_ERROR"),
    ({"mime_type": "image/png", "size_bytes": 16 * 1024 * 1024}, "FILE_TOO_LARGE"),
    ({"mime_type": "video/mp4", "size_bytes": 201 * 1024 * 1024}, "FILE_TOO_LARGE"),
    ({"mime_type": "image/png", "size_bytes": 0}, "VALIDATION_ERROR"),
    ({"mime_type": "image/png", "size_bytes": 10, "extra": 1}, "VALIDATION_ERROR"),
])
def test_upload_url_validation(client_a, payload, code):
    res = client_a.post("/api/v1/assets/upload_url/", payload, format="json")
    assert res.status_code == 400 and res.json()["meta"]["error_code"] == code


def test_upload_flow_and_server_generated_key(client_a, image_file):
    res = client_a.post("/api/v1/assets/upload_url/",
                        {"mime_type": "image/png", "size_bytes": 1, "file_name": "../../etc/passwd"}, format="json")
    asset = Asset.objects.get(id=res.json()["response_data"]["asset"]["id"])
    assert asset.storage_key.endswith("/source.png") and ".." not in asset.storage_key
    assert res.json()["response_data"]["upload"]["expires_in"] == 600

    asset_id, complete = upload_asset(client_a, image_file, "image/png")
    assert complete.status_code == 200
    data = complete.json()["response_data"]
    assert data["status"] == "ready" and (data["width"], data["height"]) == (1600, 900)


def test_complete_rejects_magic_byte_mismatch(client_a, tmp_path):
    fake = tmp_path / "fake.png"
    fake.write_bytes(b"<html>definitely not a png</html>" * 10)
    asset_id, complete = upload_asset(client_a, str(fake), "image/png")
    assert complete.status_code == 400
    assert complete.json()["meta"]["error_code"] == "UNSUPPORTED_MEDIA"
    assert Asset.objects.get(id=asset_id).status == "failed"


def test_complete_rejects_corrupt_video(client_a, tmp_path):
    fake = tmp_path / "fake.mp4"
    fake.write_bytes(b"\0\0\0\x20ftypisom" + b"\0" * 500)
    _, complete = upload_asset(client_a, str(fake), "video/mp4")
    assert complete.json()["meta"]["error_code"] == "CORRUPT_MEDIA"


def test_complete_without_upload(client_a):
    res = client_a.post("/api/v1/assets/upload_url/", {"mime_type": "image/png", "size_bytes": 100}, format="json")
    aid = res.json()["response_data"]["asset"]["id"]
    res = client_a.post(f"/api/v1/assets/{aid}/complete/")
    assert res.json()["meta"]["error_code"] == "UPLOAD_MISSING"


def test_assets_are_scoped_per_client(client_a, client_b, image_file):
    asset_id, _ = upload_asset(client_a, image_file, "image/png")
    assert client_b.get(f"/api/v1/assets/{asset_id}/").status_code == 404
    assert client_b.post(f"/api/v1/assets/{asset_id}/complete/").status_code == 404
    assert client_a.get(f"/api/v1/assets/{asset_id}/").status_code == 200


def test_signed_upload_url_is_tamper_proof(api):
    res = api.generic("PUT", "/api/v1/files/upload/?token=forged", b"x", content_type="image/png")
    assert res.status_code == 403


def test_from_url_blocks_private_addresses(client_a):
    res = client_a.post("/api/v1/assets/from_url/", {"url": "http://169.254.169.254/latest/"}, format="json")
    assert res.status_code == 400 and res.json()["meta"]["error_code"] == "URL_BLOCKED"
    res = client_a.post("/api/v1/assets/from_url/", {"url": "file:///etc/passwd"}, format="json")
    assert res.status_code == 400
