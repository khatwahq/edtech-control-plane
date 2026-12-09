"""finance's API errors, in the API's error shape (core.exceptions), each with a stable ``code``."""

from rest_framework import exceptions, status


class FinanceError(exceptions.APIException):
    status_code = status.HTTP_403_FORBIDDEN
    default_code = "forbidden"

    def __init__(self, message: str, code: str):
        super().__init__(message, code)
        self.code = code


class Forbidden(FinanceError):
    pass


class Invalid(FinanceError):
    """A request the panel refuses as asked (400), with a fixed ``code``."""

    status_code = status.HTTP_400_BAD_REQUEST


class NotFound(FinanceError):
    status_code = status.HTTP_404_NOT_FOUND


class Conflict(FinanceError):
    status_code = status.HTTP_409_CONFLICT


class AuditedConflict(Conflict):
    """A 409 that is also recorded as refused (``audit.refusals`` reads ``audited``): a money write refused by the
    panel's own state, e.g. issuing while the issuing flag is off (``issuing_disabled``)."""

    audited = True


class VersionRequired(FinanceError):
    status_code = status.HTTP_428_PRECONDITION_REQUIRED


class StaleVersion(Conflict):
    """Changed after the version the write names: nothing was changed."""

    def __init__(self):
        super().__init__("Changed by someone else meanwhile: reload, review and save again.", "stale_version")
