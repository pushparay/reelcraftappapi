"""
Error taxonomy for background processing.

RetryableError  - transient: network, storage, AI provider 5xx/429. The task retries with
                  exponential backoff + jitter, up to JOB_MAX_ATTEMPTS attempts.
PermanentError  - the input itself is the problem (bad file, unsupported codec, too long).
                  Fail immediately; retrying would only waste worker time.
JobCancelled    - the user cancelled; stop quietly.
Anything else   - unknown: fail with a generic message, full traceback goes to logs only.

Each error carries a stable error_code (for the UI) and a user-friendly message
(safe to show; never include internals, paths or signed URLs).
"""


class PipelineError(Exception):
    error_code = "PROCESSING_ERROR"
    user_message = "Something went wrong while processing your content."

    def __init__(self, user_message=None, error_code=None, internal=None):
        self.user_message = user_message or self.user_message
        if error_code:
            self.error_code = error_code
        self.internal = internal  # extra detail for logs only
        super().__init__(f"{self.error_code}: {internal or self.user_message}")


class RetryableError(PipelineError):
    error_code = "TEMPORARY_FAILURE"
    user_message = "A temporary problem interrupted processing. Please try again."


class PermanentError(PipelineError):
    error_code = "INVALID_INPUT"
    user_message = "This file can't be processed."


class JobCancelled(Exception):
    """Raised inside the pipeline when the job was cancelled by the user."""


# Stable error codes used by the UI to pick friendly copy.
class ErrorCodes:
    TIMEOUT = "TIMEOUT"
    UNKNOWN = "UNKNOWN_ERROR"
    UNSUPPORTED_MEDIA = "UNSUPPORTED_MEDIA"
    CORRUPT_MEDIA = "CORRUPT_MEDIA"
    TOO_LONG = "VIDEO_TOO_LONG"
    TOO_LARGE = "FILE_TOO_LARGE"
    FORMAT_MISMATCH = "FORMAT_NOT_ALLOWED"
    URL_BLOCKED = "URL_BLOCKED"
    URL_FETCH_FAILED = "URL_FETCH_FAILED"
    URL_NO_MEDIA = "URL_NO_MEDIA"
    VIDEO_PLATFORM_URL = "VIDEO_PLATFORM_URL"
    STORAGE = "STORAGE_ERROR"
    AI_PROVIDER = "AI_PROVIDER_ERROR"
    OUTPUT_INVALID = "OUTPUT_VERIFICATION_FAILED"
    RENDER_FAILED = "RENDER_FAILED"
