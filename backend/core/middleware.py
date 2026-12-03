import re
import uuid

from django.conf import settings

_REQUEST_ID = re.compile(r"^[A-Za-z0-9-]{8,64}$")


class RequestIdMiddleware:
    """Gives every request an id (``request.request_id``) and returns it in ``X-Request-ID``.

    An incoming id is kept only if it is short and plain (nginx sets one); anything else is replaced. A
    server-generated id is always set as well (``request.server_request_id``): it is the one the audit log stores,
    so a value a client chose (a session id, say) never reaches the audit table.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        incoming = request.headers.get("X-Request-ID", "")
        request.server_request_id = uuid.uuid4().hex
        request.request_id = incoming if _REQUEST_ID.match(incoming) else request.server_request_id
        response = self.get_response(request)
        response["X-Request-ID"] = request.request_id
        return response


class ContentSecurityPolicyMiddleware:
    """Sets the Content-Security-Policy header (Django 5.2 has no built-in CSP)."""

    def __init__(self, get_response):
        self.get_response = get_response
        self.policy = settings.CONTENT_SECURITY_POLICY

    def __call__(self, request):
        response = self.get_response(request)
        response.setdefault("Content-Security-Policy", self.policy)
        response.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=(), payment=()")
        return response
