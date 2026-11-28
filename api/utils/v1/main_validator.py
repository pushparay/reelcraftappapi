"""
request_validator: the single entry point every controller action goes through.

- reads the anonymous X-Client-Id header (a UUID the browser generates once and keeps in
  localStorage) and passes it as kwargs["client_id"]; missing/invalid ids are rejected
- parses + validates the JSON body (or query string) into a pydantic DTO -> kwargs["request_data"]
- turns typed app exceptions and pydantic errors into the standard error envelope
"""
import functools
import logging
import uuid

from pydantic import ValidationError

from api.constants.headers import CLIENT_ID_HEADER, IDEMPOTENCY_HEADER
from api.helpers.v1.exceptions import (
    BaseAppException,
    PermanentError,
    RetryableError,
    ServiceUnavailableException,
    ValidationException,
)
from api.utils.v1.http_response import error_response

logger = logging.getLogger(__name__)


def parse_client_id(request):
    raw = request.headers.get(CLIENT_ID_HEADER, "").strip()
    if not raw:
        raise ValidationException("Missing X-Client-Id header.", error_code="CLIENT_ID_REQUIRED")
    try:
        value = uuid.UUID(raw)
    except ValueError:
        raise ValidationException("X-Client-Id must be a UUID.", error_code="CLIENT_ID_INVALID")
    if value.int == 0:
        raise ValidationException("X-Client-Id must be a UUID.", error_code="CLIENT_ID_INVALID")
    return value


def _format_pydantic_errors(exc: ValidationError):
    return [
        {"field": ".".join(str(p) for p in err["loc"]), "message": err["msg"]}
        for err in exc.errors()
    ]


def request_validator(request_model=None, query_model=None, require_client=True):
    def decorator(func):
        @functools.wraps(func)
        def wrapper(self, request, *args, **kwargs):
            try:
                if require_client:
                    kwargs["client_id"] = parse_client_id(request)
                    request.client_id = kwargs["client_id"]
                idem = request.headers.get(IDEMPOTENCY_HEADER, "").strip()
                if idem:
                    if len(idem) > 128:
                        raise ValidationException("Idempotency-Key is too long (max 128).")
                    kwargs["idempotency_key"] = idem
                if request_model is not None:
                    body = request.data if isinstance(request.data, dict) else None
                    if body is None:
                        raise ValidationException("Request body must be a JSON object.")
                    kwargs["request_data"] = request_model(**body)
                if query_model is not None:
                    kwargs["query_data"] = query_model(**request.query_params.dict())
                return func(self, request, *args, **kwargs)
            except ValidationError as exc:
                details = _format_pydantic_errors(exc)
                message = details[0]["message"] if len(details) == 1 else "Invalid request."
                if len(details) == 1 and details[0]["field"]:
                    message = f"{details[0]['field']}: {details[0]['message']}"
                return error_response(ValidationException(message, details=details))
            except BaseAppException as exc:
                if exc.status_code >= 500:
                    logger.warning("Request failed: %s", exc.error_code)
                return error_response(exc)
            except RetryableError as exc:
                logger.warning("Dependency failure: %s", exc.error_code)
                return error_response(ServiceUnavailableException(exc.user_message, error_code=exc.error_code))
            except PermanentError as exc:
                return error_response(ValidationException(exc.user_message, error_code=exc.error_code))

        return wrapper

    return decorator
