"""Login limits apply per IP and per (email digest, address: exact IPv4 or IPv6 /64). Link limits apply per IP
(each link also has its own failure budget) and reset requests also have a per-email limit. MFA and step-up limits
apply per session (SECURITY_AND_PERMISSIONS.md §2)."""

import hashlib

from rest_framework.throttling import SimpleRateThrottle

from core.net import client_ip, lockout_network


def _email_key(request) -> str | None:
    email = request.data.get("email") if hasattr(request.data, "get") else None
    if not isinstance(email, str) or not email.strip():
        return None
    return hashlib.sha256(email.strip().lower().encode()).hexdigest()


class LoginIPThrottle(SimpleRateThrottle):
    scope = "login_ip"

    def get_cache_key(self, request, view):
        return self.cache_format % {"scope": self.scope, "ident": self.get_ident(request)}


class ResetAccountThrottle(SimpleRateThrottle):
    scope = "reset_account"

    def get_cache_key(self, request, view):
        key = _email_key(request)
        return self.cache_format % {"scope": self.scope, "ident": key} if key else None


class LinkIPThrottle(LoginIPThrottle):
    scope = "link_ip"


class LoginAccountThrottle(SimpleRateThrottle):
    scope = "login_account"

    def get_cache_key(self, request, view):
        key = _email_key(request)
        if key is None:
            return None
        return self.cache_format % {"scope": self.scope, "ident": f"{key}:{lockout_network(client_ip(request))}"}


class SessionThrottle(SimpleRateThrottle):
    """Per session (pending or full); by IP when there is no session."""

    scope = "mfa_session"

    def get_cache_key(self, request, view):
        session = getattr(request._request, "staff_session", None)
        ident = f"s:{session.pk}" if session is not None else f"ip:{self.get_ident(request)}"
        return self.cache_format % {"scope": self.scope, "ident": ident}


class StepUpThrottle(SessionThrottle):
    scope = "step_up_session"
