from abc import ABC, abstractmethod
from typing import Optional


class StorageAdapter(ABC):
    """
    Object storage abstraction. Buckets are private: clients only ever see short-lived
    signed URLs. Implementations must never log signed URLs (they are bearer credentials).
    Transient failures are raised as RetryableError(error_code=STORAGE_ERROR).
    """

    name = "base"

    @abstractmethod
    def create_upload_url(self, key: str, content_type: str, max_bytes: int, expires_s: int) -> dict:
        """
        Return {url, method, headers, fields, expires_in} for a direct browser upload:
        method "PUT" sends the raw file with `headers`; method "POST" sends multipart form
        data with `fields` first and the file last (field name "file").
        """

    @abstractmethod
    def create_download_url(self, key: str, expires_s: int, download_name: Optional[str] = None) -> str:
        ...

    @abstractmethod
    def object_size(self, key: str) -> Optional[int]:
        """Size in bytes, or None when the object does not exist."""

    @abstractmethod
    def read_head(self, key: str, num_bytes: int) -> bytes:
        ...

    @abstractmethod
    def download_file(self, key: str, dest_path: str) -> None:
        ...

    @abstractmethod
    def upload_file(self, src_path: str, key: str, content_type: str) -> None:
        ...

    @abstractmethod
    def delete(self, key: str) -> None:
        ...

    @abstractmethod
    def probe_target(self, key: str, expires_s: int = 300) -> str:
        """A local path or URL ffprobe can read directly (avoids downloading big videos in a request)."""

    @abstractmethod
    def ping(self) -> bool:
        ...
