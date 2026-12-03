"""Permission classes of accounts. Each one only narrows the default ``IsAuthenticated``; the pending-stage class is
used only by the anonymous endpoints on the guard allowlist."""

from rest_framework.permissions import SAFE_METHODS, BasePermission

from rbac import services as rbac

from . import services
from .exceptions import StepUpRequired


class InSessionStage(BasePermission):
    """A live session at ``stage`` (``mfa_pending`` or ``enrolment``): the password was verified, the TOTP step is
    not done. Used by the TOTP and enrolment endpoints only."""

    stage: str = ""

    def has_permission(self, request, view):
        session = getattr(request._request, "staff_session", None)
        return session is not None and session.stage == self.stage


class MfaPendingSession(InSessionStage):
    stage = services.Stage.MFA_PENDING


class EnrolmentSession(InSessionStage):
    stage = services.Stage.ENROLMENT


class IsOwner(BasePermission):
    """The user holds the Owner role (rbac; assigned on the host only)."""

    def has_permission(self, request, view):
        return rbac.is_owner(request.user)


def step_up(purpose: str) -> type[BasePermission]:
    """A permission that consumes a step-up proof for ``purpose`` (one purpose, single use, at most
    STEP_UP_SECONDS old) and otherwise answers 403 ``step_up_required``. Put it last, after the checks that may
    deny, so a proof is spent only on a request that is otherwise allowed."""
    if purpose not in services.STEP_UP_PURPOSES:
        raise ValueError(f"unknown step-up purpose {purpose!r}")

    class StepUp(BasePermission):
        step_up_purpose = purpose

        def has_permission(self, request, view):
            if request.method in SAFE_METHODS:
                raise StepUpRequired(purpose)
            method = request.method.lower()
            if method not in view.http_method_names or not callable(getattr(view, method, None)):
                return False
            session = request.auth
            if session is None or not services.consume_step_up(session, purpose):
                raise StepUpRequired(purpose)
            return True

    StepUp.__name__ = StepUp.__qualname__ = f"StepUp[{purpose}]"
    return StepUp
