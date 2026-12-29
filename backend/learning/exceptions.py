"""learning's errors, in the API's error shape (core.exceptions), each with a stable ``code``."""

from rest_framework import exceptions, status


class LearningError(exceptions.APIException):
    status_code = status.HTTP_403_FORBIDDEN
    default_code = "forbidden"

    def __init__(self, message: str, code: str):
        super().__init__(message, code)
        self.code = code


class Forbidden(LearningError):
    pass


class Conflict(LearningError):
    status_code = status.HTTP_409_CONFLICT


class StaleVersion(Conflict):
    def __init__(self):
        super().__init__("Changed by someone else meanwhile: reload, review and save again.", "stale_version")
