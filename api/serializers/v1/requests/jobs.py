from typing import Optional
from uuid import UUID

from pydantic import conint, constr

from api.constants.enums import FitMode, JobStatus, Platform, Tone
from api.utils.v1.pydantic_base_model import RequestBaseModel

HexColor = constr(regex=r"^#[0-9a-fA-F]{6}$")


class JobOptions(RequestBaseModel):
    caption_overlay: bool = True
    fit_mode: FitMode = FitMode.BLUR
    tone: Tone = Tone.FUN
    # Optional user-written hook; otherwise the AI hook is used for the overlay.
    overlay_text: Optional[constr(max_length=120)] = None
    pad_color: HexColor = "#111111"


class CreateJobRequest(RequestBaseModel):
    asset_id: UUID
    platform: Platform
    format_key: constr(min_length=1, max_length=50)
    options: JobOptions = JobOptions()


class JobListQuery(RequestBaseModel):
    page: conint(ge=1) = 1
    page_size: conint(ge=1, le=50) = 12
    status: Optional[JobStatus] = None


class RegenerateCopyRequest(RequestBaseModel):
    tone: Optional[Tone] = None
