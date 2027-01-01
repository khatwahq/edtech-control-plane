"""deployments' API errors, in the API's error shape (core.exceptions), each with a stable ``code``."""

from rest_framework import exceptions, status


class DeployError(exceptions.APIException):
    status_code = status.HTTP_403_FORBIDDEN
    default_code = "forbidden"

    def __init__(self, message: str, code: str):
        super().__init__(message, code)
        self.code = code


class Forbidden(DeployError):
    pass


class Invalid(DeployError):
    status_code = status.HTTP_400_BAD_REQUEST


class Conflict(DeployError):
    status_code = status.HTTP_409_CONFLICT


class DeployInvalidFields(Invalid):
    """400 with the fields that are wrong: ``{"contact.phone": "why"}``."""

    def __init__(self, fields: dict[str, str]):
        super().__init__("Some fields are invalid.", "invalid")
        self.fields = fields


class CheckRefused(Conflict):
    """A pre-check refused (design/phase-3.md §5.1; the codes are listed in ``deployments.prechecks``): nothing was
    created or run. Audited as a refused event."""
