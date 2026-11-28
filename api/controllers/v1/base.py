from rest_framework import viewsets

from api.utils.v1.http_response import success_response


def ok(data=None, message="Success", status=200, meta=None, headers=None):
    return success_response(data=data, message=message, status=status, meta=meta, headers=headers)


class BaseViewSet(viewsets.ViewSet):
    """ViewSets stay thin: validate (request_validator) -> call a service -> ok(dto)."""

    throttle_scope_by_action = {}

    def get_throttles(self):
        throttles = super().get_throttles()
        extra = self.throttle_scope_by_action.get(getattr(self, "action", None), [])
        return throttles + [cls() for cls in extra]
