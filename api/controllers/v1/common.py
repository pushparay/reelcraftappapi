from rest_framework.decorators import action

from api.controllers.v1.base import BaseViewSet, ok
from api.services.v1.common import features
from api.services.v1.common.health_service import HealthService
from api.utils.v1.main_validator import request_validator


class CommonViewSet(BaseViewSet):
    throttle_classes = []

    @action(detail=False, methods=["get"])
    @request_validator(require_client=False)
    def health(self, request, *args, **kwargs):
        report = HealthService.check(deep=request.query_params.get("deep", "1") != "0")
        return ok(report, message="ok" if report["status"] == "ok" else "degraded",
                  status=200 if report["status"] == "ok" else 503)

    @action(detail=False, methods=["get"])
    @request_validator(require_client=False)
    def config(self, request, *args, **kwargs):
        """Feature flags the UI needs (no secrets)."""
        return ok(features.public_config())

    @action(detail=False, methods=["get"])
    @request_validator(require_client=False)
    def ready(self, request, *args, **kwargs):
        report = HealthService.worker_ready()
        return ok(report, message="ready" if report["ready"] else "not ready", status=200 if report["ready"] else 503)
