"""features' API errors, in the API's error shape (core.exceptions), each with a stable ``code``."""

from rest_framework import exceptions, status


class FeaturesError(exceptions.APIException):
    status_code = status.HTTP_403_FORBIDDEN
    default_code = "forbidden"

    def __init__(self, message: str, code: str):
        super().__init__(message, code)
        self.code = code


class Forbidden(FeaturesError):
    pass


class Invalid(FeaturesError):
    """A package or a set the panel refuses as asked (400), with a fixed ``code``."""

    status_code = status.HTTP_400_BAD_REQUEST


class Conflict(FeaturesError):
    status_code = status.HTTP_409_CONFLICT


class VersionRequired(FeaturesError):
    status_code = status.HTTP_428_PRECONDITION_REQUIRED


class StaleVersion(Conflict):
    """Changed after the version the write names: nothing was changed. The view adds ``version`` and ``current``."""

    def __init__(self):
        super().__init__("Changed by someone else meanwhile: reload, review and save again.", "stale_version")


class RotationRefused(Invalid):
    """GAP 7: an uploaded Mac rotation the panel refuses (400, a stable ``code``, ``signer.MAC_ROTATION_REFUSALS`` and
    the upload rules), recorded as a refused event: a rotation that does not verify is security-relevant."""

    audited = True
