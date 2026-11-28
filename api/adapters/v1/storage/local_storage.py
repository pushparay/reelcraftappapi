"""
Development storage: files live under MEDIA_ROOT/storage and are uploaded/downloaded through
a signed, expiring Django view (controllers/v1/files.py), mimicking S3 pre-signed URLs so the
browser flow is identical in both modes.
"""
import shutil
import time
from pathlib import Path
from typing import Optional
from urllib.parse import urlencode

from django.conf import settings
from django.core import signing

from api.adapters.v1.storage.base import StorageAdapter

SIGNING_SALT = "reelcraft.local-storage"


class LocalStorage(StorageAdapter):
    name = "local"

    def __init__(self, root: Optional[Path] = None):
        self.root = Path(root or Path(settings.MEDIA_ROOT) / "storage").resolve()
        self.root.mkdir(parents=True, exist_ok=True)

    # --- helpers -----------------------------------------------------------------
    def path_for(self, key: str) -> Path:
        path = (self.root / key).resolve()
        if self.root not in path.parents:
            raise ValueError("invalid storage key")
        return path

    @staticmethod
    def sign(payload: dict, expires_s: int) -> str:
        return signing.dumps({**payload, "exp": int(time.time()) + int(expires_s)}, salt=SIGNING_SALT, compress=True)

    @staticmethod
    def unsign(token: str) -> Optional[dict]:
        try:
            data = signing.loads(token, salt=SIGNING_SALT)
        except signing.BadSignature:
            return None
        if int(data.get("exp", 0)) < time.time():
            return None
        return data

    def _url(self, action: str, token: str) -> str:
        return f"{settings.PUBLIC_API_BASE_URL}/api/v1/files/{action}/?{urlencode({'token': token})}"

    # --- interface ---------------------------------------------------------------
    def create_upload_url(self, key, content_type, max_bytes, expires_s):
        token = self.sign({"k": key, "op": "put", "ct": content_type, "max": max_bytes}, expires_s)
        return {"url": self._url("upload", token), "method": "PUT", "fields": {},
                "headers": {"Content-Type": content_type}, "expires_in": expires_s}

    def create_download_url(self, key, expires_s, download_name=None):
        payload = {"k": key, "op": "get"}
        if download_name:
            payload["dl"] = download_name
        return self._url("download", self.sign(payload, expires_s))

    def object_size(self, key):
        path = self.path_for(key)
        return path.stat().st_size if path.is_file() else None

    def read_head(self, key, num_bytes):
        with open(self.path_for(key), "rb") as fh:
            return fh.read(num_bytes)

    def download_file(self, key, dest_path):
        shutil.copyfile(self.path_for(key), dest_path)

    def upload_file(self, src_path, key, content_type):
        dest = self.path_for(key)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(src_path, dest)

    def write_stream(self, key, stream, max_bytes, chunk_size=1024 * 1024):
        """Used by the signed upload view. Returns bytes written; raises ValueError when too large."""
        dest = self.path_for(key)
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(dest.suffix + ".part")
        written = 0
        try:
            with open(tmp, "wb") as fh:
                while True:
                    chunk = stream.read(chunk_size)
                    if not chunk:
                        break
                    written += len(chunk)
                    if written > max_bytes:
                        raise ValueError("too large")
                    fh.write(chunk)
            tmp.replace(dest)
        finally:
            if tmp.exists():
                tmp.unlink()
        return written

    def delete(self, key):
        if not key:
            return
        path = self.path_for(key)
        if path.is_file():
            path.unlink()

    def probe_target(self, key, expires_s=300):
        return str(self.path_for(key))

    def ping(self):
        return self.root.is_dir()
