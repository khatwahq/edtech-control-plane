"""The project's only DRF authentication class (settings.REST_FRAMEWORK).

- The user comes from StaffSessionMiddleware (a live, full session); there is no other way in.
- CSRF is enforced on every unsafe request, **anonymous ones included** (login CSRF), unlike DRF's
  SessionAuthentication, which checks only authenticated requests.
- A full session whose IP prefix changed answers ``403 step_up_required`` to any write until a TOTP step-up
  (SECURITY_AND_PERMISSIONS.md §5.4); reads continue. Views marked ``allowed_during_ip_change`` (step-up, logout) pass.
- Not authenticated answers 401 (``WWW-Authenticate: Session``), so the SPA can tell "sign in" from "forbidden".
"""

from rest_framework import exceptions
from rest_framework.authentication import BaseAuthentication, CSRFCheck

from . import services
from .exceptions import StepUpRequired

SAFE_METHODS = {"GET", "HEAD", "OPTIONS", "TRACE"}


def _dummy_get_response(request):  # pragma: no cover - never called
    return None


class StaffSessionAuthentication(BaseAuthentication):
    def authenticate(self, request):
        if request.method not in SAFE_METHODS:
            self.enforce_csrf(request)
        user = getattr(request._request, "user", None)
        session = getattr(request._request, "staff_session", None)
        if user is None or not user.is_authenticated or session is None:
            return None
        if session.ip_change_pending and request.method not in SAFE_METHODS:
            view = (getattr(request, "parser_context", None) or {}).get("view")
            if not getattr(view, "allowed_during_ip_change", False):
                raise StepUpRequired(services.IP_CHANGED_PURPOSE)
        return user, session

    def enforce_csrf(self, request):
        check = CSRFCheck(_dummy_get_response)
        check.process_request(request)
        reason = check.process_view(request, None, (), {})
        if reason:
            raise exceptions.PermissionDenied(f"CSRF Failed: {reason}", code="csrf_failed")

    def authenticate_header(self, request):
        return "Session"
