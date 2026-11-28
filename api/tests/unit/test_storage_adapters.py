import base64
import json

import pytest

from api.adapters.v1.storage.local_storage import LocalStorage
from api.adapters.v1.storage.s3_storage import S3Storage


@pytest.fixture
def s3(settings):
    settings.AWS_STORAGE_BUCKET_NAME = "reelcraft-test"
    settings.AWS_ACCESS_KEY_ID = "AKIATEST"
    settings.AWS_SECRET_ACCESS_KEY = "secret"
    settings.AWS_S3_REGION_NAME = "us-east-1"
    return S3Storage()


def test_s3_upload_is_presigned_post_with_size_and_type_limits(s3):
    upload = s3.create_upload_url("uploads/c/a/source.png", "image/png", 15 * 1024 * 1024, 600)
    assert upload["method"] == "POST" and upload["expires_in"] == 600
    fields = upload["fields"]
    assert fields["key"] == "uploads/c/a/source.png" and fields["Content-Type"] == "image/png"
    policy = json.loads(base64.b64decode(fields["policy"]))
    assert ["content-length-range", 1, 15 * 1024 * 1024] in policy["conditions"]
    assert {"Content-Type": "image/png"} in policy["conditions"]


def test_s3_download_url_is_signed_and_sets_filename(s3):
    url = s3.create_download_url("outputs/x/output.jpg", 600, download_name="post.jpg")
    assert "X-Amz-Signature=" in url and "X-Amz-Expires=600" in url
    assert "response-content-disposition=attachment" in url


def test_local_tokens_expire_and_reject_tampering(tmp_path):
    token = LocalStorage.sign({"k": "a", "op": "get"}, 60)
    assert LocalStorage.unsign(token)["k"] == "a"
    assert LocalStorage.unsign(token[:-2] + "xx") is None
    assert LocalStorage.unsign(LocalStorage.sign({"k": "a"}, -1)) is None


def test_local_storage_blocks_path_traversal(tmp_path):
    with pytest.raises(ValueError):
        LocalStorage(root=tmp_path).path_for("../../etc/passwd")


def test_liveness_endpoint_ignores_host_header(client):
    # Health checkers often use an internal hostname that isn't in ALLOWED_HOSTS.
    res = client.get("/healthz", HTTP_HOST="10.0.0.12:10000")
    assert res.status_code == 200 and res.content == b"ok"
