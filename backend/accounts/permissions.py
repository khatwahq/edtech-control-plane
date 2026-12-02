"""Permission classes of accounts. Each one only narrows the default ``IsAuthenticated``; the pending-stage class is
used only by the anonymous endpoints on the guard allowlist."""

from rest_framework.permissions import BasePermission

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


class IsOwnerFlag(BasePermission):
    """TEMPORARY (until rbac, PR 3): the ``is_owner`` flag set by host-side commands only."""

    def has_permission(self, request, view):
        return bool(getattr(request.user, "is_owner", False))


def step_up(purpose: str) -> type[BasePermission]:
    """A permission that consumes a step-up proof for ``purpose`` (one purpose, single use, at most
    STEP_UP_SECONDS old) and otherwise answers 403 ``step_up_required``. Put it last, after the checks that may
    deny, so a proof is spent only on a request that is otherwise allowed."""
    if purpose not in services.STEP_UP_PURPOSES:
        raise ValueError(f"unknown step-up purpose {purpose!r}")

    class StepUp(BasePermission):
        step_up_purpose = purpose

        def has_permission(self, request, view):
            if request.method == "OPTIONS":  # metadata only: never spend a proof on it
                raise StepUpRequired(purpose)
            session = request.auth
            if session is None or not services.consume_step_up(session, purpose):
                raise StepUpRequired(purpose)
            return True

    StepUp.__name__ = StepUp.__qualname__ = f"StepUp[{purpose}]"
    return StepUp
