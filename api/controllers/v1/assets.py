from rest_framework.decorators import action

from api.controllers.v1.base import BaseViewSet, ok
from api.serializers.v1.requests.assets import FromUrlRequest, UploadUrlRequest
from api.services.v1.assets.asset_service import AssetService
from api.services.v1.jobs.job_presenter import present_asset
from api.utils.v1.main_validator import request_validator
from api.utils.v1.throttling import UploadClientThrottle


class AssetsViewSet(BaseViewSet):
    throttle_scope_by_action = {"upload_url": [UploadClientThrottle], "from_url": [UploadClientThrottle]}

    @action(detail=False, methods=["post"])
    @request_validator(UploadUrlRequest)
    def upload_url(self, request, *args, **kwargs):
        asset, upload = AssetService.create_upload(kwargs["client_id"], kwargs["request_data"])
        return ok({"asset": present_asset(asset), "upload": upload}, message="Upload URL created", status=201)

    @action(detail=True, methods=["post"])
    @request_validator()
    def complete(self, request, pk=None, *args, **kwargs):
        asset = AssetService.complete_upload(kwargs["client_id"], pk)
        return ok(present_asset(asset), message="Upload verified")

    @action(detail=False, methods=["post"])
    @request_validator(FromUrlRequest)
    def from_url(self, request, *args, **kwargs):
        asset = AssetService.create_from_url(kwargs["client_id"], kwargs["request_data"])
        return ok(present_asset(asset), message="URL accepted", status=201)

    @request_validator()
    def retrieve(self, request, pk=None, *args, **kwargs):
        return ok(present_asset(AssetService.get_for_client(kwargs["client_id"], pk)))
