"""Rate limits of SECURITY_AND_PERMISSIONS.md §2: login 5/min per IP and 10/hour per account; TOTP and recovery
codes 5/min per session; reset and enrolment links 5/min per IP and 3/hour per account. Account keys use a digest of
the normalized email, for unknown emails too, so a limit never reveals whether an account exists."""

import hashlib

from rest_framework.throttling import SimpleRateThrottle


def _email_key(request) -> str | None:
    email = request.data.get("email") if hasattr(request.data, "get") else None
    if not isinstance(email, str) or not email.strip():
        return None
    return hashlib.sha256(email.strip().lower().encode()).hexdigest()


class LoginIPThrottle(SimpleRateThrottle):
    scope = "login_ip"

    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}


class LoginAccountThrottle(SimpleRateThrottle):
    scope = "login_account"

    def get_cache_key(self, request, view):
        key = _email_key(request)
        return self.cache_format % {"scope": self.scope, "ident": key} if key else None


class LinkIPThrottle(LoginIPThrottle):
    scope = "link_ip"


class ResetAccountThrottle(LoginAccountThrottle):
    scope = "reset_account"


class SessionThrottle(SimpleRateThrottle):
    """Per session (pending or full); by IP when there is no session."""

    scope = "mfa_session"

    def get_cache_key(self, request, view):
        session = getattr(request._request, "staff_session", None)
        ident = f"s:{session.pk}" if session is not None else f"ip:{self.get_ident(request)}"
        return self.cache_format % {"scope": self.scope, "ident": ident}


class StepUpThrottle(SessionThrottle):
    scope = "step_up_session"
