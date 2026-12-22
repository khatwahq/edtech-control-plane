"""envbackup's errors, in the API's error shape (core.exceptions), each with a stable ``code``."""

from rest_framework import exceptions, status


class EnvBackupError(exceptions.APIException):
    status_code = status.HTTP_403_FORBIDDEN
    default_code = "forbidden"

    def __init__(self, message: str, code: str):
        super().__init__(message, code)
        self.code = code


class Forbidden(EnvBackupError):
    pass


class Invalid(EnvBackupError):
    status_code = status.HTTP_400_BAD_REQUEST


class Conflict(EnvBackupError):
    status_code = status.HTTP_409_CONFLICT


class NotFound(EnvBackupError):
    status_code = status.HTTP_404_NOT_FOUND
