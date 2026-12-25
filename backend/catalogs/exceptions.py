"""catalogs' API errors, in the API's error shape (core.exceptions), each with a stable ``code``."""

from rest_framework import exceptions, status


class CatalogError(exceptions.APIException):
    status_code = status.HTTP_403_FORBIDDEN
    default_code = "forbidden"

    def __init__(self, message: str, code: str):
        super().__init__(message, code)
        self.code = code


class Forbidden(CatalogError):
    pass


class Invalid(CatalogError):
    status_code = status.HTTP_400_BAD_REQUEST


class NotFound(CatalogError):
    status_code = status.HTTP_404_NOT_FOUND


class Conflict(CatalogError):
    status_code = status.HTTP_409_CONFLICT


class VersionRequired(CatalogError):
    status_code = status.HTTP_428_PRECONDITION_REQUIRED


class StaleVersion(Conflict):
    """Changed after the version the write names: nothing was changed. The view adds ``current``."""

    def __init__(self):
        super().__init__("Changed by someone else meanwhile: reload, review and save again.", "stale_version")
