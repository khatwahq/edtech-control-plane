from rest_framework import exceptions, status


class StepUpRequired(exceptions.PermissionDenied):
    """403 ``step_up_required``. The body names the purpose the proof must be for (ARCHITECTURE.md §8)."""

    default_code = "step_up_required"
    default_detail = "Confirm with a code from your authenticator."

    def __init__(self, purpose: str):
        super().__init__()
        self.extra = {"purpose": purpose}


class InvalidCredentials(exceptions.APIException):
    """One answer for every sign-in failure: unknown user, wrong password, locked account, wrong code."""

    status_code = status.HTTP_400_BAD_REQUEST
    default_code = "invalid_credentials"
    default_detail = "The sign-in details are not valid."


class InvalidLink(exceptions.APIException):
    status_code = status.HTTP_400_BAD_REQUEST
    default_code = "invalid_link"
    default_detail = "This link, code or password is not valid, or the link has expired."


class SessionEnded(exceptions.NotAuthenticated):
    """401: the request's session was revoked, or its account closed, after the request was admitted. Read again under
    the account row lock by every write that depends on the session (``require_live_session``)."""

    default_code = "session_ended"
    default_detail = "Your session has ended. Sign in again."
