from django.db import models

from api.constants.enums import AssetKind, AssetStatus
from api.models.v1.base import BaseModel


class Asset(BaseModel):
    """A source the user provided: an uploaded image/video or a product/media URL."""

    client_id = models.UUIDField(db_index=True)
    kind = models.CharField(max_length=10, choices=AssetKind.choices)
    status = models.CharField(max_length=10, choices=AssetStatus.choices, default=AssetStatus.PENDING)
    source_url = models.URLField(max_length=2048, null=True, blank=True)
    # Server-generated object key. User supplied file names are never used for storage.
    storage_key = models.CharField(max_length=512, blank=True, default="")
    mime_type = models.CharField(max_length=100, blank=True, default="")
    size_bytes = models.BigIntegerField(null=True, blank=True)
    width = models.PositiveIntegerField(null=True, blank=True)
    height = models.PositiveIntegerField(null=True, blank=True)
    duration_s = models.FloatField(null=True, blank=True)
    # Scraped title/description/price for URL imports; probe details for uploads.
    metadata = models.JSONField(default=dict, blank=True)

    class Meta(BaseModel.Meta):
        db_table = "assets"
        indexes = [models.Index(fields=["client_id", "-created_at"])]

    @property
    def input_kind(self) -> str:
        """
        What the asset counts as for format rules: a link to a video file is a video, a link to an
        image file is an image, and a web page is a "url" (its product image is extracted later).
        """
        if self.kind == AssetKind.URL:
            resolved = self.metadata.get("resolved_kind") or self.metadata.get("link_kind")
            return resolved if resolved in ("image", "video") else AssetKind.URL
        return self.kind

    def __str__(self):
        return f"Asset({self.id}, {self.kind}, {self.status})"
