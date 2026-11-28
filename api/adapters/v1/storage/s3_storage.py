import logging
from typing import Optional

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from django.conf import settings

from api.adapters.v1.storage.base import StorageAdapter
from api.helpers.v1.exceptions import ErrorCodes, RetryableError

logger = logging.getLogger(__name__)


class S3Storage(StorageAdapter):
    name = "s3"

    def __init__(self):
        self.bucket = settings.AWS_STORAGE_BUCKET_NAME
        self.client = boto3.client(
            "s3",
            region_name=settings.AWS_S3_REGION_NAME,
            endpoint_url=settings.AWS_S3_ENDPOINT_URL,
            aws_access_key_id=settings.AWS_ACCESS_KEY_ID or None,
            aws_secret_access_key=settings.AWS_SECRET_ACCESS_KEY or None,
            config=Config(signature_version="s3v4", retries={"max_attempts": 3, "mode": "standard"},
                          connect_timeout=5, read_timeout=30),
        )

    def _fail(self, op, key, exc):
        # Log the operation and key only: never the signed URL or credentials.
        logger.warning("S3 %s failed for key=%s: %s", op, key, type(exc).__name__)
        raise RetryableError("Storage is temporarily unavailable.", error_code=ErrorCodes.STORAGE,
                             internal=f"s3 {op} {type(exc).__name__}")

    def create_upload_url(self, key, content_type, max_bytes, expires_s):
        # Pre-signed POST (not PUT) so S3 itself enforces the size limit and the content type.
        try:
            post = self.client.generate_presigned_post(
                Bucket=self.bucket,
                Key=key,
                Fields={"Content-Type": content_type},
                Conditions=[{"Content-Type": content_type}, ["content-length-range", 1, max_bytes]],
                ExpiresIn=expires_s,
            )
        except (BotoCoreError, ClientError) as exc:
            self._fail("presign_post", key, exc)
        return {"url": post["url"], "method": "POST", "fields": post["fields"], "headers": {},
                "expires_in": expires_s}

    def create_download_url(self, key, expires_s, download_name=None):
        params = {"Bucket": self.bucket, "Key": key}
        if download_name:
            params["ResponseContentDisposition"] = f'attachment; filename="{download_name}"'
        try:
            return self.client.generate_presigned_url("get_object", Params=params, ExpiresIn=expires_s)
        except (BotoCoreError, ClientError) as exc:
            self._fail("presign_get", key, exc)

    def object_size(self, key) -> Optional[int]:
        try:
            head = self.client.head_object(Bucket=self.bucket, Key=key)
            return int(head["ContentLength"])
        except ClientError as exc:
            if exc.response.get("Error", {}).get("Code") in ("404", "NoSuchKey", "NotFound"):
                return None
            self._fail("head", key, exc)
        except BotoCoreError as exc:
            self._fail("head", key, exc)

    def read_head(self, key, num_bytes):
        try:
            obj = self.client.get_object(Bucket=self.bucket, Key=key, Range=f"bytes=0-{num_bytes - 1}")
            return obj["Body"].read()
        except (BotoCoreError, ClientError) as exc:
            self._fail("get_range", key, exc)

    def download_file(self, key, dest_path):
        try:
            self.client.download_file(self.bucket, key, dest_path)
        except (BotoCoreError, ClientError) as exc:
            self._fail("download", key, exc)

    def upload_file(self, src_path, key, content_type):
        try:
            self.client.upload_file(src_path, self.bucket, key, ExtraArgs={"ContentType": content_type})
        except (BotoCoreError, ClientError) as exc:
            self._fail("upload", key, exc)

    def delete(self, key):
        if not key:
            return
        try:
            self.client.delete_object(Bucket=self.bucket, Key=key)
        except (BotoCoreError, ClientError) as exc:
            self._fail("delete", key, exc)

    def probe_target(self, key, expires_s=300):
        return self.create_download_url(key, expires_s)

    def ping(self):
        try:
            self.client.head_bucket(Bucket=self.bucket)
            return True
        except (BotoCoreError, ClientError):
            return False
