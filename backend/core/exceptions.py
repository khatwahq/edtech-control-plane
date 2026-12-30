"""One error shape for the whole API: ``{status, code, message, fields}`` (ARCHITECTURE.md §8; ``fields``: ``_fields``).

Three additions: a 401 for a request whose session cookie is no longer valid (revoked, expired, or bound to another
browser) has the code ``session_expired``; an exception with an ``extra`` dict (``step_up_required`` names its
``purpose``) adds those keys to the body; one with a ``fields``
dict (``core.currencies``) keeps its own code and message and names its fields.
"""

from rest_framework import status as http_status
from rest_framework.response import Response
from rest_framework.settings import api_settings
from rest_framework.views import exception_handler


def _first_message(detail) -> str:
    if isinstance(detail, list) and detail:
        return _first_message(detail[0])
    if isinstance(detail, dict) and detail:
        return _first_message(next(iter(detail.values())))
    return str(detail)


def _nested(value) -> list[tuple[str, object]]:
    """The named or numbered parts of a nested error: of an object its fields, of a list its rows that have one."""
    if isinstance(value, dict):
        return [(str(key), part) for key, part in value.items()]
    if isinstance(value, list) and any(isinstance(part, dict | list) for part in value):
        return [(str(place), part) for place, part in enumerate(value) if part]
    return []


def _messages(value) -> list[str]:
    """Every message inside a field's error, each once, in order."""
    if parts := _nested(value):
        return list(dict.fromkeys(text for _, part in parts for text in _messages(part)))
    if isinstance(value, dict):
        return []
    return [str(item) for item in (value if isinstance(value, list) else [value])]


def _fields(detail: dict) -> dict[str, list[str]]:
    """``{field: [message]}``. A nested field has a key of its own beside its parent's, joined by dots, a list's rows by
    their place from 0 (``first_version.plan``, ``items.2.version``); the parent holds all the messages inside it."""
    found: dict[str, list[str]] = {}

    def add(path: str, value) -> None:
        found[path] = _messages(value)
        for name, part in _nested(value):
            if name != api_settings.NON_FIELD_ERRORS_KEY:  # of the parent as a whole: the parent's key says it
                add(f"{path}.{name}", part)

    for name, value in detail.items():
        add(str(name), value)
    return found


def api_exception_handler(exc, context):
    response = exception_handler(exc, context)
    if response is None:
        return None  # unexpected errors: Django returns a plain 500 with no details (DEBUG is off)
    detail = getattr(exc, "detail", response.data)
    codes = exc.get_codes() if hasattr(exc, "get_codes") else "error"
    fields: dict = {}
    if isinstance(detail, dict) and "detail" not in detail:
        fields = _fields(detail)
        code = "invalid"
        message = "Some fields are invalid."
    else:
        inner = detail.get("detail") if isinstance(detail, dict) else detail
        code = codes.get("detail", "error") if isinstance(codes, dict) else codes
        if isinstance(code, list):
            code = code[0] if code else "error"
        message = _first_message(inner)
        fields = _fields(getattr(exc, "fields", None) or {})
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
