"""onboarding's errors, in the API's error shape (core.exceptions), each with a stable ``code``."""

from rest_framework import exceptions, status


class OnboardingError(exceptions.APIException):
    status_code = status.HTTP_403_FORBIDDEN
    default_code = "forbidden"

    def __init__(self, message: str, code: str):
        super().__init__(message, code)
        self.code = code


class Forbidden(OnboardingError):
    pass


class Invalid(OnboardingError):
    status_code = status.HTTP_400_BAD_REQUEST


class Conflict(OnboardingError):
    status_code = status.HTTP_409_CONFLICT


class NotFound(OnboardingError):
    status_code = status.HTTP_404_NOT_FOUND


class VersionRequired(OnboardingError):
    status_code = status.HTTP_428_PRECONDITION_REQUIRED


class StaleVersion(Conflict):
    def __init__(self):
        super().__init__("Changed by someone else meanwhile: reload, review and save again.", "stale_version")


class ProblemsFound(Invalid):
    """The step cannot be finished: ``extra`` carries the problems by field."""

    def __init__(self, problems: dict):
        super().__init__("Some fields need a look before this step can be finished.", "brand_has_problems")
        self.extra = {"problems": problems}
