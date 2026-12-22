"""aireviewer's API errors, in the API's error shape (core.exceptions), each with a stable ``code``."""

from rest_framework import exceptions, status


class AiReviewerError(exceptions.APIException):
    status_code = status.HTTP_403_FORBIDDEN
    default_code = "forbidden"

    def __init__(self, message: str, code: str):
        super().__init__(message, code)
        self.code = code


class Forbidden(AiReviewerError):
    pass


class Invalid(AiReviewerError):
    status_code = status.HTTP_400_BAD_REQUEST


class NotFound(AiReviewerError):
    status_code = status.HTTP_404_NOT_FOUND


class Conflict(AiReviewerError):
    status_code = status.HTTP_409_CONFLICT


class ServiceFailed(AiReviewerError):
    """The service could not be used: 502. Never 401 or 403, which the panel's own session means."""

    status_code = status.HTTP_502_BAD_GATEWAY
