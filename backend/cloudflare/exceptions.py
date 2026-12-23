"""cloudflare's errors, in the API's error shape (core.exceptions), each with a stable ``code``."""

from rest_framework import exceptions, status


class CloudflareError(exceptions.APIException):
    status_code = status.HTTP_403_FORBIDDEN
    default_code = "forbidden"

    def __init__(self, message: str, code: str):
        super().__init__(message, code)
        self.code = code


class Invalid(CloudflareError):
    status_code = status.HTTP_400_BAD_REQUEST


class Conflict(CloudflareError):
    status_code = status.HTTP_409_CONFLICT


class NotFound(CloudflareError):
    status_code = status.HTTP_404_NOT_FOUND
