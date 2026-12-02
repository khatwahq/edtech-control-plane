"""One error shape for the whole API: ``{status, code, message, fields}`` (ARCHITECTURE.md §8).

Two additions: a 401 for a request whose session cookie is no longer valid (revoked, expired, or bound to another
browser) has the code ``session_expired``; an exception with an ``extra`` dict (``step_up_required`` names its
``purpose``) adds those keys to the body.
"""

from rest_framework import status as http_status
from rest_framework.response import Response
from rest_framework.views import exception_handler


def _first_message(detail) -> str:
    if isinstance(detail, list) and detail:
        return _first_message(detail[0])
    if isinstance(detail, dict) and detail:
        return _first_message(next(iter(detail.values())))
    return str(detail)


def api_exception_handler(exc, context):
    response = exception_handler(exc, context)
    if response is None:
        return None  # unexpected errors: Django returns a plain 500 with no details (DEBUG is off)
    detail = getattr(exc, "detail", response.data)
    codes = exc.get_codes() if hasattr(exc, "get_codes") else "error"
    fields: dict = {}
    if isinstance(detail, dict) and "detail" not in detail:
        fields = {
            key: [str(item) for item in (value if isinstance(value, list) else [value])]
            for key, value in detail.items()
        }
        code = "invalid"
        message = "Some fields are invalid."
    else:
        inner = detail.get("detail") if isinstance(detail, dict) else detail
        code = codes.get("detail", "error") if isinstance(codes, dict) else codes
        if isinstance(code, list):
            code = code[0] if code else "error"
        message = _first_message(inner)
    if response.status_code == http_status.HTTP_429_TOO_MANY_REQUESTS:
        code = "throttled"
    request = context.get("request")
    if response.status_code == http_status.HTTP_401_UNAUTHORIZED and (
        getattr(request, "session_state", None) == "expired"
    ):
        code, message = "session_expired", "Your session has ended. Sign in again."
    body = {"status": response.status_code, "code": str(code), "message": message, "fields": fields}
    for key, value in (getattr(exc, "extra", None) or {}).items():
        body.setdefault(key, value)
    return Response(
        body,
        status=response.status_code,
        headers={key: value for key, value in response.items() if key in {"Retry-After", "WWW-Authenticate"}},
    )
