from rest_framework.decorators import action

from api.controllers.v1.base import BaseViewSet, ok
from api.serializers.v1.requests.jobs import CreateJobRequest, JobListQuery, RegenerateCopyRequest
from api.services.v1.jobs.job_presenter import present_job, present_job_list_item
from api.services.v1.jobs.job_service import JobService
from api.utils.v1.main_validator import request_validator
from api.utils.v1.throttling import JobCreateClientThrottle, JobCreateIpThrottle


class JobsViewSet(BaseViewSet):
    _job_throttles = [JobCreateClientThrottle, JobCreateIpThrottle]
    throttle_scope_by_action = {"create": _job_throttles, "retry": _job_throttles,
                                "regenerate_copy": _job_throttles}

    @request_validator(CreateJobRequest)
    def create(self, request, *args, **kwargs):
        job, created = JobService.create(kwargs["client_id"], kwargs["request_data"], kwargs.get("idempotency_key"))
        job = JobService.get_for_client(kwargs["client_id"], job.id)
        return ok(present_job(job), message="Job created" if created else "Existing job returned",
                  status=201 if created else 200, meta={"idempotent_replay": not created})

    @request_validator(query_model=JobListQuery)
    def list(self, request, *args, **kwargs):
        items, meta = JobService.list_for_client(kwargs["client_id"], kwargs["query_data"])
        return ok([present_job_list_item(j) for j in items], meta={"pagination": meta})

    @request_validator()
    def retrieve(self, request, pk=None, *args, **kwargs):
        return ok(present_job(JobService.get_for_client(kwargs["client_id"], pk)))

    @request_validator()
    def destroy(self, request, pk=None, *args, **kwargs):
        JobService.delete(kwargs["client_id"], pk)
        return ok({"id": pk}, message="Job deleted")

    @action(detail=True, methods=["post"])
    @request_validator()
    def retry(self, request, pk=None, *args, **kwargs):
        return ok(present_job(JobService.retry(kwargs["client_id"], pk)), message="Job re-queued")

    @action(detail=True, methods=["post"])
    @request_validator()
    def cancel(self, request, pk=None, *args, **kwargs):
        return ok(present_job(JobService.cancel(kwargs["client_id"], pk)), message="Job cancelled")

    @action(detail=True, methods=["post"])
    @request_validator(RegenerateCopyRequest)
    def regenerate_copy(self, request, pk=None, *args, **kwargs):
        job = JobService.regenerate_copy(kwargs["client_id"], pk, kwargs["request_data"].tone)
        return ok(present_job(job), message="Copy regenerated")
