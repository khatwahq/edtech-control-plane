"""notifications' errors, in the API's error shape (core.exceptions), each with a stable ``code``."""

from rest_framework import exceptions, status


class NotificationsError(exceptions.APIException):
    status_code = status.HTTP_403_FORBIDDEN
    default_code = "forbidden"

    def __init__(self, message: str, code: str):
        super().__init__(message, code)
        self.code = code


class Forbidden(NotificationsError):
    pass


class Conflict(NotificationsError):
    status_code = status.HTTP_409_CONFLICT


class NotFound(NotificationsError):
    status_code = status.HTTP_404_NOT_FOUND


class VersionRequired(NotificationsError):
    status_code = status.HTTP_428_PRECONDITION_REQUIRED


class StaleVersion(Conflict):
    """Changed after the version the write names: nothing was changed. The view adds ``version`` and ``current``."""

    def __init__(self):
        super().__init__("Changed by someone else meanwhile: reload, review and try again.", "stale_version")
