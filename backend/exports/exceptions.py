"""exports' errors, in the API's error shape (core.exceptions), each with a stable ``code``."""

from rest_framework import exceptions, status


class ExportError(exceptions.APIException):
    status_code = status.HTTP_400_BAD_REQUEST
    default_code = "invalid"

    def __init__(self, message: str, code: str):
        super().__init__(message, code)
        self.code = code


class Forbidden(ExportError):
    status_code = status.HTTP_403_FORBIDDEN


class Invalid(ExportError):
    pass


class TooManyRows(ExportError):
    status_code = status.HTTP_409_CONFLICT
