"""selfupdate's errors, in the API's error shape (core.exceptions), each with a stable ``code``."""

from rest_framework import exceptions, status


class SelfUpdateError(exceptions.APIException):
    status_code = status.HTTP_409_CONFLICT
    default_code = "conflict"

    def __init__(self, message: str, code: str):
        super().__init__(message, code)
        self.code = code


class Conflict(SelfUpdateError):
    pass


class Forbidden(SelfUpdateError):
    status_code = status.HTTP_403_FORBIDDEN
