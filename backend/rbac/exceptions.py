"""rbac's errors, in the API's error shape (core.exceptions): each has a stable ``code`` the SPA can rely on."""

from rest_framework import exceptions, status


class RbacError(exceptions.APIException):
    status_code = status.HTTP_403_FORBIDDEN
    default_code = "forbidden"
    default_detail = "You cannot do this."

    def __init__(self, message: str, code: str):
        super().__init__(message, code)
        self.code = code


class Forbidden(RbacError):
    """An escalation, an action on one's own role, the Owner role, or an action on a user who is not a subset."""


class Invalid(RbacError):
    status_code = status.HTTP_400_BAD_REQUEST


class Conflict(RbacError):
    status_code = status.HTTP_409_CONFLICT


class VersionRequired(RbacError):
    """A whole-list write that does not name the version it was made on (428 Precondition Required)."""

    status_code = status.HTTP_428_PRECONDITION_REQUIRED


class StaleVersion(Conflict):
    """The role or role set changed after the version the write names: nothing was changed. The view adds the
    current ``version`` and the current state (``current``) to the answer."""

    def __init__(self):
        super().__init__("Changed by someone else meanwhile: reload, review and save again.", "stale_version")


class HostError(Exception):
    """A host-side command refused (management commands turn it into a CommandError)."""
