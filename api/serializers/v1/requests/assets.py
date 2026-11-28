from typing import Optional

from pydantic import HttpUrl, conint, constr, validator

from api.constants.media import MIME_KIND
from api.utils.v1.pydantic_base_model import RequestBaseModel


class UploadUrlRequest(RequestBaseModel):
    mime_type: constr(max_length=100)
    size_bytes: conint(gt=0)
    # Only kept (sanitised) as a display label; never used to build storage keys.
    file_name: Optional[constr(max_length=255)] = None

    @validator("mime_type")
    def supported_mime(cls, v):
        v = v.lower()
        if v not in MIME_KIND:
            raise ValueError("Unsupported file type. Use JPEG, PNG, WebP, MP4, MOV or WebM.")
        return v


class FromUrlRequest(RequestBaseModel):
    url: HttpUrl

    @validator("url")
    def scheme_and_length(cls, v):
        if v.scheme not in ("http", "https"):
            raise ValueError("Only http and https URLs are supported.")
        if len(str(v)) > 2048:
            raise ValueError("URL is too long.")
        return v
