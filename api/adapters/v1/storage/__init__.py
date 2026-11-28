from functools import lru_cache

from django.conf import settings

from api.adapters.v1.storage.base import StorageAdapter


@lru_cache(maxsize=1)
def get_storage() -> StorageAdapter:
    if settings.STORAGE_BACKEND == "s3":
        from api.adapters.v1.storage.s3_storage import S3Storage

        return S3Storage()
    from api.adapters.v1.storage.local_storage import LocalStorage

    return LocalStorage()
