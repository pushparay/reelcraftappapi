from django.db import models


class AssetKind(models.TextChoices):
    IMAGE = "image", "Image"
    VIDEO = "video", "Video"
    URL = "url", "URL"


class AssetStatus(models.TextChoices):
    PENDING = "pending", "Pending upload"
    READY = "ready", "Ready"
    FAILED = "failed", "Failed"


class Platform(models.TextChoices):
    INSTAGRAM = "instagram", "Instagram"
    TIKTOK = "tiktok", "TikTok"
    YOUTUBE = "youtube", "YouTube"


class JobStatus(models.TextChoices):
    QUEUED = "queued", "Queued"
    PROCESSING = "processing", "Processing"
    SUCCEEDED = "succeeded", "Succeeded"
    FAILED = "failed", "Failed"
    CANCELLED = "cancelled", "Cancelled"


TERMINAL_STATUSES = {JobStatus.SUCCEEDED, JobStatus.FAILED, JobStatus.CANCELLED}
ACTIVE_STATUSES = {JobStatus.QUEUED, JobStatus.PROCESSING}


class FitMode(models.TextChoices):
    CROP = "crop", "Smart crop"
    PAD = "pad", "Pad"
    BLUR = "blur", "Blurred background"


class Tone(models.TextChoices):
    FUN = "fun", "Fun"
    PROFESSIONAL = "professional", "Professional"
    LUXURY = "luxury", "Luxury"


class JobStage:
    QUEUED = "queued"
    DOWNLOADING = "downloading"
    ANALYSING = "analysing"
    RENDERING = "rendering"
    UPLOADING = "uploading"
    DONE = "done"
