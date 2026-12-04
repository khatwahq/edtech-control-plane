"""fleet's errors, in the API's error shape (core.exceptions), each with a stable ``code``."""

from rest_framework import exceptions, status


class FleetError(exceptions.APIException):
    status_code = status.HTTP_403_FORBIDDEN
    default_code = "forbidden"

    def __init__(self, message: str, code: str):
        super().__init__(message, code)
        self.code = code


class Forbidden(FleetError):
    pass


class Invalid(FleetError):
    """A request the server will not carry out as asked (400), with a fixed ``code``."""

    status_code = status.HTTP_400_BAD_REQUEST


class Conflict(FleetError):
    status_code = status.HTTP_409_CONFLICT


class NotFound(FleetError):
    status_code = status.HTTP_404_NOT_FOUND


class VersionRequired(FleetError):
    status_code = status.HTTP_428_PRECONDITION_REQUIRED


class StaleVersion(Conflict):
    """Changed after the version the write names: nothing was changed. The view adds ``version`` and ``current``."""

    def __init__(self):
        super().__init__("Changed by someone else meanwhile: reload, review and save again.", "stale_version")
