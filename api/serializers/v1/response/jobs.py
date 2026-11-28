from datetime import datetime
from typing import List, Optional
from uuid import UUID

from api.serializers.v1.response.assets import AssetResponse
from api.utils.v1.pydantic_base_model import ResponseBaseModel


class JobEventResponse(ResponseBaseModel):
    status: str
    stage: str
    message: str
    created_at: datetime


class JobCopy(ResponseBaseModel):
    hook: str
    title: str
    caption: str
    hashtags: List[str]
    alt_text: str
    provider: str
    simulated: bool


class JobResponse(ResponseBaseModel):
    id: UUID
    platform: str
    format_key: str
    format: Optional[dict]
    options: dict
    status: str
    progress: int
    stage: str
    attempts: int
    error_code: str
    error_message: str
    output_url: Optional[str]
    download_url: Optional[str]
    thumbnail_url: Optional[str]
    output_mime: str
    output_meta: dict
    copy_: Optional[JobCopy]
    asset: AssetResponse
    events: List[JobEventResponse] = []
    expired: bool
    created_at: datetime
    started_at: Optional[datetime]
    finished_at: Optional[datetime]

    def to_dict(self):
        data = self.dict()
        data["copy"] = data.pop("copy_")
        return data


class JobListItem(ResponseBaseModel):
    id: UUID
    platform: str
    format_key: str
    status: str
    progress: int
    stage: str
    error_code: str
    thumbnail_url: Optional[str]
    output_mime: str
    asset_kind: str
    hook: str
    expired: bool
    created_at: datetime
    finished_at: Optional[datetime]
