from django.db import models

from api.constants.enums import JobStatus, Platform
from api.models.v1.asset import Asset
from api.models.v1.base import BaseModel


class GenerationJob(BaseModel):
    client_id = models.UUIDField(db_index=True)
    asset = models.ForeignKey(Asset, on_delete=models.PROTECT, related_name="jobs")
    platform = models.CharField(max_length=20, choices=Platform.choices)
    format_key = models.CharField(max_length=50)
    # caption_overlay (bool), fit_mode (crop|pad|blur), tone, overlay_text, pad_color
    options = models.JSONField(default=dict, blank=True)

    status = models.CharField(max_length=12, choices=JobStatus.choices, default=JobStatus.QUEUED, db_index=True)
    progress = models.PositiveSmallIntegerField(default=0)
    stage = models.CharField(max_length=40, default="queued")
    attempts = models.PositiveSmallIntegerField(default=0)
    error_code = models.CharField(max_length=60, blank=True, default="")
    error_message = models.CharField(max_length=500, blank=True, default="")
    # Celery task id of the current dispatch: a re-delivered message carries the same id,
    # which lets the worker safely resume a job it had already claimed (see job_state.claim).
    task_id = models.CharField(max_length=64, blank=True, default="")

    output_key = models.CharField(max_length=512, blank=True, default="")
    thumbnail_key = models.CharField(max_length=512, blank=True, default="")
    output_mime = models.CharField(max_length=50, blank=True, default="")
    output_meta = models.JSONField(default=dict, blank=True)

    # AI copy
    hook = models.CharField(max_length=200, blank=True, default="")
    title = models.CharField(max_length=200, blank=True, default="")
    caption = models.TextField(blank=True, default="")
    hashtags = models.JSONField(default=list, blank=True)
    alt_text = models.CharField(max_length=500, blank=True, default="")
    ai_provider = models.CharField(max_length=40, blank=True, default="")
    ai_simulated = models.BooleanField(default=False)

    idempotency_key = models.CharField(max_length=128, null=True, blank=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    expired = models.BooleanField(default=False)

    class Meta(BaseModel.Meta):
        db_table = "generation_jobs"
        constraints = [
            models.UniqueConstraint(
                fields=["client_id", "idempotency_key"],
                condition=models.Q(idempotency_key__isnull=False),
                name="uniq_job_idempotency_per_client",
            )
        ]
        indexes = [
            models.Index(fields=["client_id", "-created_at"]),
            models.Index(fields=["status", "started_at"]),
        ]

    def __str__(self):
        return f"Job({self.id}, {self.platform}/{self.format_key}, {self.status})"


class JobEvent(models.Model):
    """Append-only audit trail of every status transition and stage change."""

    job = models.ForeignKey(GenerationJob, on_delete=models.CASCADE, related_name="events")
    status = models.CharField(max_length=12, choices=JobStatus.choices)
    stage = models.CharField(max_length=40, blank=True, default="")
    message = models.CharField(max_length=500, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "job_events"
        ordering = ("created_at", "id")
