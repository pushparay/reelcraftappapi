import logging

from rest_framework import exceptions as drf_exceptions
from rest_framework.response import Response

from api.helpers.v1.exceptions import BaseAppException
from api.utils.v1.base_response import build_envelope, build_error_envelope

logger = logging.getLogger(__name__)


def success_response(data=None, message="Success", status=200, meta=None, headers=None):
    return Response(build_envelope(message, data, meta), status=status, headers=headers)


def error_response(exc: BaseAppException, headers=None):
    return Response(
        build_error_envelope(exc.message, exc.error_code, exc.details),
        status=exc.status_code,
        headers=headers,
    )


def drf_exception_handler(exc, context):
    """Render every DRF / app exception in the standard envelope."""
    if isinstance(exc, BaseAppException):
        return error_response(exc)
    if isinstance(exc, drf_exceptions.Throttled):
        headers = {"Retry-After": str(int(exc.wait))} if exc.wait else None
        return Response(
            build_error_envelope("Too many requests. Please try again later.", "TOO_MANY_REQUESTS"),
            status=429,
            headers=headers,
        )
    if isinstance(exc, drf_exceptions.APIException):
        code = exc.get_codes() if isinstance(exc.get_codes(), str) else "API_ERROR"
        return Response(build_error_envelope(str(exc.detail), str(code).upper()), status=exc.status_code)
    logger.exception("Unhandled API error")
    return Response(build_error_envelope("Internal server error.", "INTERNAL_ERROR"), status=500)
