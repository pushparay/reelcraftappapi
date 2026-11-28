"""
Typed exceptions. Controllers never build error responses by hand: services raise one of
these and the request_validator / DRF exception handler turns it into the standard envelope.
"""


class BaseAppException(Exception):
    status_code = 400
    error_code = "BAD_REQUEST"
    default_message = "The request could not be processed."

    def __init__(self, message=None, error_code=None, details=None):
        self.message = message or self.default_message
        if error_code:
            self.error_code = error_code
        self.details = details
        super().__init__(self.message)


class ValidationException(BaseAppException):
    status_code = 400
    error_code = "VALIDATION_ERROR"
    default_message = "Invalid request."


class NotFoundException(BaseAppException):
    status_code = 404
    error_code = "NOT_FOUND"
    default_message = "Resource not found."


class ConflictException(BaseAppException):
    status_code = 409
    error_code = "CONFLICT"
    default_message = "The resource is not in a state that allows this action."


class ForbiddenException(BaseAppException):
    status_code = 403
    error_code = "FORBIDDEN"
    default_message = "You are not allowed to perform this action."


class TooManyRequestsException(BaseAppException):
    status_code = 429
    error_code = "TOO_MANY_REQUESTS"
    default_message = "Too many requests. Please slow down."


class ServiceUnavailableException(BaseAppException):
    status_code = 503
    error_code = "SERVICE_UNAVAILABLE"
    default_message = "A dependency is unavailable. Please try again shortly."
