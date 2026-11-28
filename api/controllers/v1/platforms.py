from api.controllers.v1.base import BaseViewSet, ok
from api.services.v1.platforms.formats_service import FormatsService
from api.utils.v1.main_validator import request_validator


class PlatformsViewSet(BaseViewSet):
    @request_validator(require_client=False)
    def list(self, request, *args, **kwargs):
        return ok(FormatsService.as_public_dict())
