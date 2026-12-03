"""releases' errors, in the API's error shape (core.exceptions), each with a stable ``code``. No message ever carries
text from the network, a URL or the token."""

from rest_framework import exceptions, status


class ReleasesError(exceptions.APIException):
    status_code = status.HTTP_403_FORBIDDEN
    default_code = "forbidden"

    def __init__(self, message: str, code: str):
        super().__init__(message, code)
        self.code = code


class Forbidden(ReleasesError):
    pass


class Conflict(ReleasesError):
    status_code = status.HTTP_409_CONFLICT


class NotFound(ReleasesError):
    status_code = status.HTTP_404_NOT_FOUND


class VersionRequired(ReleasesError):
    status_code = status.HTTP_428_PRECONDITION_REQUIRED


class StaleVersion(Conflict):
    """Changed after the version the write names: nothing was changed. The view adds ``version`` and ``current``."""

    def __init__(self):
        super().__init__("Changed by someone else meanwhile: reload, review and save again.", "stale_version")


class CoolingDown(exceptions.Throttled):
    """A poll started less than ``services.COOLDOWN`` ago: 429 ``throttled`` with ``Retry-After`` (the API's shape for
    every 429) and ``reason: cooldown``."""

    def __init__(self, wait_seconds: int):
        super().__init__(wait=wait_seconds, detail=f"A poll ran less than a minute ago: try again in {wait_seconds} s.")
        self.wait_seconds = wait_seconds
        self.extra = {"reason": "cooldown", "retry_after": wait_seconds}


class PollFailed(ReleasesError):
    """The poll ran and failed; ``code`` is one of ``ReleasePollState.ErrorCode``."""

    status_code = status.HTTP_502_BAD_GATEWAY

    def __init__(self, code: str):
        super().__init__("The release poll failed; see the error code.", code)
        self.status_code = UNAVAILABLE.get(code, status.HTTP_502_BAD_GATEWAY)


UNAVAILABLE = {"not_configured": status.HTTP_503_SERVICE_UNAVAILABLE}  # the panel's setup, not GitHub, is missing
