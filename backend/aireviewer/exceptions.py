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


class VersionRequired(AiReviewerError):
    status_code = status.HTTP_428_PRECONDITION_REQUIRED


class StaleVersion(Conflict):
    """Changed after the version the write names: nothing was changed. The answer carries the current ``version``."""

    def __init__(self, version: int):
        super().__init__("Changed by someone else meanwhile: reload, review and save again.", "stale_version")
        self.extra = {"version": version}


class SettingsForbidden(Forbidden):
    """``settings``: the names of the service's settings the refusal is about."""

    def __init__(self, message: str, code: str, settings):
        super().__init__(message, code)
        self.extra = {"settings": sorted(settings)}


class SettingsConflict(Conflict):
    """``settings``: the names of the service's settings the refusal is about."""

    def __init__(self, message: str, code: str, settings):
        super().__init__(message, code)
        self.extra = {"settings": sorted(settings)}


class TooSoon(exceptions.Throttled):
    """A provider was tested less than a minute ago: 429 ``throttled`` with ``Retry-After`` and ``retry_after``, the
    API's shape for every 429."""

    code = "throttled"

    def __init__(self, wait_seconds: int):
        super().__init__(wait=wait_seconds, detail="This connection was tested less than a minute ago. Wait a minute.")
        self.extra = {"reason": "cooldown", "retry_after": wait_seconds}
