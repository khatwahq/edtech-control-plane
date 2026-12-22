"""The network code of the AI Speaking Reviewer's admin API (decisions 18 and 52), and nothing else.

- One host, from ``AI_REVIEWER_BASE_URL`` (``https://host[:port]``, no path, user, query or fragment), with certificate
  and host-name verification. Redirects are never followed. One attempt: no retry (a write whose answer is lost has an
  unknown outcome, and the caller says so).
- ``AI_REVIEWER_ADMIN_KEY`` goes into the ``X-Admin-Key`` header of requests to that host and nowhere else: never
  stored, logged, audited, returned or put in an error. Both are read from the environment at call time; unless both are
  usable the integration is off and nothing is sent.
- Every answer is parsed strictly into the fields the panel uses: a wrong type, a float where a whole number belongs or
  an unknown status is ``bad_response``. No response body is ever logged or put in an error: one of them holds a new
  client key.
"""

from __future__ import annotations

import http.client
import json
import os
import re
import ssl
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime
from urllib.parse import urlsplit

URL_ENV = "AI_REVIEWER_BASE_URL"
KEY_ENV = "AI_REVIEWER_ADMIN_KEY"
TIMEOUT_SECONDS = 8  # two calls still fit inside gunicorn's 30 s
MAX_BODY = 1024 * 1024
MAX_WHOLE = 2**63 - 1
# printable ASCII without spaces: anything else is refused BEFORE http.client, whose header check quotes the value
_ADMIN_KEY = re.compile(r"[\x21-\x7e]{16,255}")
_HOST = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?")
_ISSUED_KEY = re.compile(r"[\x21-\x7e]{20,255}")

NOT_CONFIGURED, NETWORK, UNAUTHORIZED, NOT_FOUND, CONFLICT, REJECTED, BAD_RESPONSE = (
    "not_configured",
    "network",
    "unauthorized",
    "not_found",
    "conflict",
    "rejected",
    "bad_response",
)

TENANT_STATUSES = ("active", "suspended")
REQUEST_STATUSES = ("pending", "approved", "rejected")


class ServiceError(Exception):
    """A failed call. Its text is the fixed code only. ``sent`` is False when nothing left the panel."""

    def __init__(self, code: str, *, sent: bool = True):
        super().__init__(code)
        self.code = code
        self.sent = sent


@dataclass(frozen=True)
class Tenant:
    id: uuid.UUID
    slug: str
    name: str
    status: str
    cycle_day: int
    pool_ms: int
    default_student_ms: int


@dataclass(frozen=True)
class Key:
    id: uuid.UUID
    label: str
    prefix: str
    revoked_at: datetime | None
    last_used_at: datetime | None
    created_at: datetime


@dataclass(frozen=True)
class IssuedKey:
    key: Key
    value: str = field(repr=False)  # the raw key, shown once; repr=False keeps it out of tracebacks and logs


@dataclass(frozen=True)
class Standing:
    cycle_start: date
    limit_ms: int
    used_ms: int
    remaining_ms: int


@dataclass(frozen=True)
class Usage:
    cycle_start: date
    attempts: int
    billed_ms: int
    cost_micro_usd: int
    storage_bytes: int


@dataclass(frozen=True)
class ExtraRequest:
    id: uuid.UUID
    tenant_id: uuid.UUID
    ms: int
    status: str
    note: str
    cycle_start: date | None
    created_at: datetime
    decided_at: datetime | None


# --- configuration --------------------------------------------------------------------------------------------------


def _config() -> tuple[str, int, str]:
    url = os.environ.get(URL_ENV, "").strip()
    admin_key = os.environ.get(KEY_ENV, "")
    try:
        parts = urlsplit(url)
        host, port = parts.hostname or "", parts.port or 443
    except ValueError:
        raise ServiceError(NOT_CONFIGURED, sent=False) from None
    if (
        parts.scheme != "https"
        or not _HOST.fullmatch(host)
        or "@" in parts.netloc
        or parts.path not in ("", "/")
        or parts.query
        or parts.fragment
        or not _ADMIN_KEY.fullmatch(admin_key)
    ):
        raise ServiceError(NOT_CONFIGURED, sent=False)
    return host, port, admin_key


def configured() -> bool:
    try:
        _config()
    except ServiceError:
        return False
    return True


# --- one request ----------------------------------------------------------------------------------------------------


def _reject_constant(value: str):
    raise ValueError("non-standard JSON constant")


def _request(method: str, path: str, body: dict | None = None, *, expect: int = 200):
    host, port, admin_key = _config()
    headers = {"Accept": "application/json", "User-Agent": "control-plane", "X-Admin-Key": admin_key}
    payload = None
    if body is not None:
        payload = json.dumps(body).encode("ascii")
        headers["Content-Type"] = "application/json"
    connection = http.client.HTTPSConnection(host, port, timeout=TIMEOUT_SECONDS, context=ssl.create_default_context())
    try:
        connection.request(method, path, body=payload, headers=headers)
        response = connection.getresponse()
        data = response.read(MAX_BODY + 1)
        status = response.status
    except (OSError, http.client.HTTPException, ValueError):  # ValueError's text may quote a header: dropped
        raise ServiceError(NETWORK) from None
    finally:
        connection.close()
    if status in (401, 403):
        raise ServiceError(UNAUTHORIZED)
    if status == 404:
        raise ServiceError(NOT_FOUND)
    if status == 409:
        raise ServiceError(CONFLICT)
    if status == 422:
        raise ServiceError(REJECTED)
    if status != expect or len(data) > MAX_BODY:
        raise ServiceError(BAD_RESPONSE)  # a redirect included: it is never followed
    try:
        return json.loads(data.decode("utf-8"), parse_constant=_reject_constant)
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise ServiceError(BAD_RESPONSE) from None


# --- strict parsing -------------------------------------------------------------------------------------------------


def _text(value, limit: int) -> str:
    if not isinstance(value, str) or len(value) > limit:
        raise ValueError("text")
    return value


def _whole(value) -> int:
    if type(value) is not int or not 0 <= value <= MAX_WHOLE:  # a float or a boolean is never a duration or money
        raise ValueError("whole number")
    return value


def _one_of(value, allowed: tuple[str, ...]) -> str:
    if value not in allowed:
        raise ValueError("choice")
    return value


def _uuid(value) -> uuid.UUID:
    return uuid.UUID(_text(value, 36))


def _day(value) -> date:
    return date.fromisoformat(_text(value, 10))


def _moment(value) -> datetime:
    return datetime.fromisoformat(_text(value, 40).replace("Z", "+00:00"))


def _maybe(parse, value):
    return None if value is None else parse(value)


def _tenant(row: dict) -> Tenant:
    return Tenant(
        id=_uuid(row["id"]),
        slug=_text(row["slug"], 64),
        name=_text(row["name"], 200),
        status=_one_of(row["status"], TENANT_STATUSES),
        cycle_day=_whole(row["cycle_day"]),
        pool_ms=_whole(row["pool_ms"]),
        default_student_ms=_whole(row["default_student_ms"]),
    )


def _key(row: dict) -> Key:
    return Key(
        id=_uuid(row["id"]),
        label=_text(row["label"], 100),
        prefix=_text(row["prefix"], 16),
        revoked_at=_maybe(_moment, row["revoked_at"]),
        last_used_at=_maybe(_moment, row["last_used_at"]),
        created_at=_moment(row["created_at"]),
    )


def _issued(row: dict) -> IssuedKey:
    value = row["key"]
    if not isinstance(value, str) or not _ISSUED_KEY.fullmatch(value):
        raise ValueError("key")
    return IssuedKey(key=_key(row), value=value)


def _standing(row: dict) -> Standing:
    return Standing(
        cycle_start=_day(row["cycle_start"]),
        limit_ms=_whole(row["tenant_limit_ms"]),
        used_ms=_whole(row["tenant_used_ms"]),
        remaining_ms=_whole(row["tenant_remaining_ms"]),
    )


def _usage(row: dict) -> Usage:
    return Usage(
        cycle_start=_day(row["cycle_start"]),
        attempts=_whole(row["attempts"]),
        billed_ms=_whole(row["billed_ms"]),
        cost_micro_usd=_whole(row["cost_micro_usd"]),
        storage_bytes=_whole(row["storage_bytes"]),
    )


def _extra(row: dict) -> ExtraRequest:
    return ExtraRequest(
        id=_uuid(row["id"]),
        tenant_id=_uuid(row["tenant_id"]),
        ms=_whole(row["ms"]),
        status=_one_of(row["status"], REQUEST_STATUSES),
        note=_text(row["note"], 500),
        cycle_start=_maybe(_day, row["cycle_start"]),
        created_at=_moment(row["created_at"]),
        decided_at=_maybe(_moment, row["decided_at"]),
    )


def _parse(parse, data):
    try:
        if not isinstance(data, dict):
            raise ValueError("object")
        return parse(data)
    except (KeyError, ValueError, TypeError):
        # from None: a parsing error's text can quote the value, and one of the values is a new key
        raise ServiceError(BAD_RESPONSE) from None


def _parse_list(parse, data) -> list:
    if not isinstance(data, list):
        raise ServiceError(BAD_RESPONSE)
    return [_parse(parse, row) for row in data]


# --- the admin routes -----------------------------------------------------------------------------------------------
# Every id in a path is a uuid.UUID the caller built, so a path holds nothing a user typed.


def list_tenants() -> list[Tenant]:
    return _parse_list(_tenant, _request("GET", "/admin/tenants"))


def get_tenant(tenant_id: uuid.UUID) -> Tenant:
    return _parse(_tenant, _request("GET", f"/admin/tenants/{uuid.UUID(str(tenant_id))}"))


def create_tenant(body: dict) -> Tenant:
    return _parse(_tenant, _request("POST", "/admin/tenants", body, expect=201))


def update_tenant(tenant_id: uuid.UUID, body: dict) -> Tenant:
    return _parse(_tenant, _request("PATCH", f"/admin/tenants/{uuid.UUID(str(tenant_id))}", body))


def list_keys(tenant_id: uuid.UUID) -> list[Key]:
    return _parse_list(_key, _request("GET", f"/admin/tenants/{uuid.UUID(str(tenant_id))}/keys"))


def create_key(tenant_id: uuid.UUID, label: str) -> IssuedKey:
    path = f"/admin/tenants/{uuid.UUID(str(tenant_id))}/keys"
    return _parse(_issued, _request("POST", path, {"label": label}, expect=201))


def revoke_key(tenant_id: uuid.UUID, key_id: uuid.UUID) -> Key:
    path = f"/admin/tenants/{uuid.UUID(str(tenant_id))}/keys/{uuid.UUID(str(key_id))}"
    return _parse(_key, _request("DELETE", path))


def standing(tenant_id: uuid.UUID) -> Standing:
    return _parse(_standing, _request("GET", f"/admin/tenants/{uuid.UUID(str(tenant_id))}/standing"))


def usage(tenant_id: uuid.UUID) -> Usage:
    return _parse(_usage, _request("GET", f"/admin/tenants/{uuid.UUID(str(tenant_id))}/usage"))


def list_extra_requests(status: str | None = None) -> list[ExtraRequest]:
    query = f"?status={_one_of(status, REQUEST_STATUSES)}" if status else ""
    return _parse_list(_extra, _request("GET", f"/admin/extra-requests{query}"))


def decide_extra_request(request_id: uuid.UUID, decision: str) -> ExtraRequest:
    action = _one_of(decision, ("approve", "reject"))
    return _parse(_extra, _request("POST", f"/admin/extra-requests/{uuid.UUID(str(request_id))}/{action}"))
