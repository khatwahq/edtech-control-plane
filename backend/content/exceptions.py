"""content's API errors, in the API's error shape (core.exceptions), each with a stable ``code``."""

from rest_framework import exceptions, status


class ContentError(exceptions.APIException):
    status_code = status.HTTP_403_FORBIDDEN
    default_code = "forbidden"

    def __init__(self, message: str, code: str):
        super().__init__(message, code)
        self.code = code


class Forbidden(ContentError):
    pass


class Invalid(ContentError):
    status_code = status.HTTP_400_BAD_REQUEST


class NotFound(ContentError):
    status_code = status.HTTP_404_NOT_FOUND


class Conflict(ContentError):
    status_code = status.HTTP_409_CONFLICT


class VersionRequired(ContentError):
    status_code = status.HTTP_428_PRECONDITION_REQUIRED


class StaleVersion(Conflict):
    """Changed after the version the write names: nothing was changed. The answer carries the current ``version``."""

    def __init__(self, version: int):
        super().__init__("Changed by someone else meanwhile: reload, review and save again.", "stale_version")
        self.extra = {"version": version}


class ContentRefused(Invalid):
    """Some parts of the document are refused. ``problems`` names each place and why, never what was written there."""

    def __init__(self, problems: list[dict]):
        super().__init__("Some of this content cannot be used. See the list.", "content_refused")
        self.extra = {"problems": problems}
