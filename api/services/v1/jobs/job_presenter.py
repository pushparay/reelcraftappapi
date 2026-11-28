"""Build response DTOs for jobs (signed URLs are generated per request and expire)."""
from api.serializers.v1.response.assets import AssetResponse
from api.serializers.v1.response.jobs import JobCopy, JobEventResponse, JobListItem, JobResponse
from api.services.v1.jobs.job_service import JobService
from api.services.v1.platforms.formats_service import FormatsService


def present_asset(asset):
    return AssetResponse.from_orm(asset).dict()


def present_job(job):
    output_url, download_url, thumb_url = JobService.signed_urls(job)
    fmt = FormatsService.get_format(job.platform, job.format_key)
    copy = None
    if job.caption or job.hook:
        copy = JobCopy(hook=job.hook, title=job.title, caption=job.caption, hashtags=job.hashtags or [],
                       alt_text=job.alt_text, provider=job.ai_provider, simulated=job.ai_simulated)
    return JobResponse(
        id=job.id, platform=job.platform, format_key=job.format_key,
        format=fmt.dict() if fmt else None, options=job.options, status=job.status, progress=job.progress,
        stage=job.stage, attempts=job.attempts, error_code=job.error_code, error_message=job.error_message,
        output_url=output_url, download_url=download_url, thumbnail_url=thumb_url, output_mime=job.output_mime,
        output_meta=job.output_meta, copy_=copy, asset=AssetResponse.from_orm(job.asset),
        events=[JobEventResponse.from_orm(e) for e in job.events.all()], expired=job.expired,
        created_at=job.created_at, started_at=job.started_at, finished_at=job.finished_at,
    ).to_dict()


def present_job_list_item(job):
    _, _, thumb_url = JobService.signed_urls(job)
    return JobListItem(
        id=job.id, platform=job.platform, format_key=job.format_key, status=job.status, progress=job.progress,
        stage=job.stage, error_code=job.error_code, thumbnail_url=thumb_url, output_mime=job.output_mime,
        asset_kind=job.asset.kind, hook=job.hook, expired=job.expired, created_at=job.created_at,
        finished_at=job.finished_at,
    ).dict()
