from datetime import datetime
from typing import Optional
from uuid import UUID

from api.utils.v1.pydantic_base_model import ResponseBaseModel


class AssetResponse(ResponseBaseModel):
    id: UUID
    kind: str
    status: str
    source_url: Optional[str]
    mime_type: str
    size_bytes: Optional[int]
    width: Optional[int]
    height: Optional[int]
    duration_s: Optional[float]
    metadata: dict
    created_at: datetime
