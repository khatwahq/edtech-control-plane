"""The network code that reads a library's use at the hosted-video service, and nothing else. Only the hourly command
runs it, in ``web`` (``video.usage_reader``): no worker holds its credential.

- One fixed host, with certificate and host-name verification. Redirects are never followed. One attempt: no retry.
- **It only reads**: the one request there is here is a GET without a body, and a test says so.
- ``VSTREAM_ACCOUNT_KEY`` (scope ``analytics:read``, never the account's administration credential) is read from the
  environment at call time and goes into the ``Authorization`` header of requests to that host and nowhere else: never
  stored, logged, audited, returned or put in an error. Unless it is usable nothing is sent.
- Answers are capped and parsed strictly: a value of a wrong type fails the whole reading, and is never read as 0. A
  value that is missing or null is None: not given. No answer is ever logged or put in an error.
"""

from __future__ import annotations

import http.client
import json
import os
import re
import signal
import ssl
import uuid
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date

HOST = "api.v-stream.net"
LIBRARIES = "/api/v1/libraries"
KEY_ENV = "VSTREAM_ACCOUNT_KEY"
TIMEOUT_SECONDS = 8  # of each step on the wire
ANSWER_SECONDS = 20  # of a whole request: one that trickles in does not hold the run
MAX_BODY = 1024 * 1024
MAX_DAYS = 4000  # of the trend: how far back it goes is undocumented
MAX_WHOLE = 2**63 - 1
# printable ASCII without spaces: anything else is refused BEFORE http.client, whose header check quotes the value
_ACCOUNT_KEY = re.compile(r"[\x21-\x7e]{16,255}")
_WORD = re.compile(r"[a-z0-9_]{1,64}")
_DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")

NOT_CONFIGURED, NETWORK, UNAUTHORIZED, NOT_FOUND, REJECTED, TOO_SOON, BAD_RESPONSE = (
    "not_configured",
    "network",
    "unauthorized",
    "not_found",
    "rejected",
    "too_soon",
    "bad_response",
)


class ReadError(Exception):
    """A failed read. Its text is the fixed code only."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Traffic:
    """One day of the trend. None: the answer did not hold it."""

    bandwidth_bytes: int | None
    views: int | None


@dataclass(frozen=True)
class Use:
    storage_bytes: int | None
    play_seconds_total: int | None
    days: dict[date, Traffic]  # by the service's own date


@dataclass(frozen=True)
class Drm:
    policy: str | None
    billing_mode: str | None


def key_given() -> bool:
    """Whether the environment holds anything at all: one that cannot be used fails each read (``not_configured``)."""
    return bool(os.environ.get(KEY_ENV))


def _reject_constant(value: str):
    raise ValueError("non-standard JSON constant")


class _TooSlow(Exception):
    pass


@contextmanager
def _within(seconds: float):
    """Ends whatever the network code waits for: the connection, the headers and the body together. The socket's own
    timeout starts again with every byte. A timer signal, so for the main thread alone: the command's."""

    def stop(*_):
        raise _TooSlow

    before = signal.signal(signal.SIGALRM, stop)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, before)


def _get(path: str):
    account_key = os.environ.get(KEY_ENV, "")
    if not _ACCOUNT_KEY.fullmatch(account_key):
        raise ReadError(NOT_CONFIGURED)
    headers = {"Accept": "application/json", "User-Agent": "control-plane", "Authorization": f"Bearer {account_key}"}
    connection = http.client.HTTPSConnection(HOST, 443, timeout=TIMEOUT_SECONDS, context=ssl.create_default_context())
    try:
        with _within(ANSWER_SECONDS):
            connection.request("GET", path, headers=headers)
            response = connection.getresponse()
            data = response.read(MAX_BODY + 1)
            status = response.status
    except (_TooSlow, OSError, http.client.HTTPException, ValueError):  # ValueError's text may quote a header: dropped
        raise ReadError(NETWORK) from None
    finally:
        connection.close()
    if status in (401, 403):
        raise ReadError(UNAUTHORIZED)
    if status == 404:
        raise ReadError(NOT_FOUND)
    if status == 429:
        raise ReadError(TOO_SOON)
    if 400 <= status < 500 and status != 408:
        raise ReadError(REJECTED)
    if status != 200 or len(data) > MAX_BODY:
        raise ReadError(BAD_RESPONSE)  # a redirect included: it is never followed
    try:
        return json.loads(data.decode("utf-8"), parse_constant=_reject_constant)
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise ReadError(BAD_RESPONSE) from None


# --- strict parsing -------------------------------------------------------------------------------------------------


def _object(value) -> dict:
    if not isinstance(value, dict):
        raise ValueError("object")
    return value


def _whole(value) -> int | None:
    if value is None:
        return None
    if type(value) is not int or not 0 <= value <= MAX_WHOLE:
        raise ValueError("whole number")
    return value


def _word(value) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not _WORD.fullmatch(value):
        raise ValueError("word")
    return value


def _day(value) -> date:
    if not isinstance(value, str) or not _DAY.fullmatch(value):
        raise ValueError("day")
    return date.fromisoformat(value)


def _trend(value) -> dict[date, Traffic]:
    if value is None:
        return {}
    if not isinstance(value, list) or len(value) > MAX_DAYS:
        raise ValueError("trend")
    days = {}
    for item in map(_object, value):
        day = _day(item.get("date"))
        if day in days:
            raise ValueError("a day twice")  # which of the two is right cannot be told
        days[day] = Traffic(_whole(item.get("bandwidth_bytes")), _whole(item.get("views")))
    return days


def _use(answer) -> Use:
    body = _object(answer)
    # every documented answer of a library stands in ``data``; whether this one does is not said
    body = _object(body["data"]) if "data" in body else body
    _whole(body.get("bandwidth_bytes"))  # totals of an unknown period: checked as the rest, not kept
    _whole(body.get("views_count"))
    found = Use(
        _whole(body.get("storage_bytes")),
        _whole(body.get("play_duration_seconds")),
        _trend(body.get("bandwidth_trend_daily")),
    )
    if found.storage_bytes is None and not found.days:
        raise ValueError("nothing to keep")
    return found


def _drm(answer, library_id: uuid.UUID) -> Drm:
    row = _object(_object(answer)["data"])
    if not isinstance(row["uuid"], str) or uuid.UUID(row["uuid"]) != library_id:
        raise ValueError("another library")
    return Drm(_word(row.get("drm_policy")), _word(row.get("enterprise_drm_billing_mode")))


def _parse(parse, *given):
    try:
        return parse(*given)
    except (KeyError, ValueError, TypeError):
        raise ReadError(BAD_RESPONSE) from None  # a parsing error's text can quote the value


def use(library_id: uuid.UUID) -> Use:
    return _parse(_use, _get(f"{LIBRARIES}/{uuid.UUID(str(library_id))}/analytics"))


def drm(library_id: uuid.UUID) -> Drm:
    return _parse(_drm, _get(f"{LIBRARIES}/{uuid.UUID(str(library_id))}"), library_id)
