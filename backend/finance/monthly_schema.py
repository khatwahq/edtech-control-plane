"""The monthly report, schema ``edtech-monthly/1`` (design/finance.md §2.2), and its envelope.

**The envelope** (the request body): ``{"payload": <base64url of the payload bytes, no padding>, "signed_by":
"sha256:<64 hex>", "sig": <base64url of the 64-byte signature>}``, and once, ``"public": <base64url of the 32 public
bytes>`` when the server presents its key (§2.3). Nothing else.

**The payload** is parsed only after its signature is checked (``finance.monthly``). Strict: an unknown key, a missing
key, a duplicated key, a wrong type, a number that is not an integer in its bounds, a string that is not an enum value
or does not match its strict pattern, or a list over its cap refuses the whole report with one fixed code and never an
echo of the input. There is no free-text string, so no field can hold a person's data: counts and sums per Cairo day,
per payment method and per currency only. Amounts are **integers of minor units** (a JSON number with a fraction, an
exponent or a boolean is refused, never rounded).

The shared test vector is ``finance/schema/monthly-v1.json`` (the platform's generator tests against the same file).
"""

from __future__ import annotations

import calendar
import json
import re
from datetime import UTC, date, datetime
from typing import Any

from . import report_signature

SCHEMA = "edtech-monthly/1"
TZ = "Africa/Cairo"
MAX_BYTES = 32 * 1024  # the whole request body (the edge refuses more too)
MAX_MINOR = 10**13
MAX_COUNT = 10**9
MAX_VERSION = 10**6
MAX_CURRENCIES = 5
MAX_DAYS = 31 * 5 * 10
MAX_REFUNDS = 5 * 10 * 5

_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
_SLUG = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
_PERIOD = re.compile(r"^(?P<year>[0-9]{4})-(?P<month>0[1-9]|1[0-2])$")
_DAY = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
_STAMP = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$")
_CURRENCY = re.compile(r"^[A-Z]{3}$")
_METHOD = re.compile(r"^[A-Z][A-Z0-9_]{1,19}$")
_FINGERPRINT = re.compile(r"^sha256:[0-9a-f]{64}$")

KEYS = (
    "schema",
    "server",
    "client",
    "period",
    "version",
    "generated_at",
    "tz",
    "currencies",
    "days",
    "totals",
    "cancelled_count",
    "pending_at_close",
    "enrollments",
    "refunds",
)
DAY_KEYS = ("day", "currency", "method", "paid_count", "paid_minor")
TOTAL_KEYS = ("currency", "method", "paid_count", "paid_minor")
REFUND_KEYS = ("currency", "method", "refund_count", "refund_minor")


class Invalid(Exception):
    """Refused whole. ``code`` is fixed; the input is never echoed."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


# --- JSON, strictly ----------------------------------------------------------------------------------------------


def _no_constant(name):
    raise ValueError(name)  # NaN, Infinity


def _no_duplicates(pairs):
    data = {}
    for key, value in pairs:
        if key in data:
            raise Invalid("duplicate_key")
        data[key] = value
    return data


def _load(raw: bytes) -> Any:
    try:
        return json.loads(raw.decode("utf-8"), parse_constant=_no_constant, object_pairs_hook=_no_duplicates)
    except Invalid:
        raise
    except (ValueError, UnicodeError, RecursionError):
        raise Invalid("not_json") from None


# --- the envelope ------------------------------------------------------------------------------------------------


def parse_envelope(body: bytes) -> dict:
    """The envelope's parts as bytes, or ``bad_envelope``. ``public`` is None when not presented."""
    try:
        data = _load(body)
    except Invalid:
        raise Invalid("bad_envelope") from None
    if not isinstance(data, dict) or not {"payload", "signed_by", "sig"} <= set(data) <= {
        "payload",
        "signed_by",
        "sig",
        "public",
    }:
        raise Invalid("bad_envelope")
    signed_by = data["signed_by"]
    payload = report_signature.b64url_decode(data["payload"])
    signature = report_signature.b64url_decode(data["sig"])
    public = report_signature.b64url_decode(data["public"]) if "public" in data else None
    if (
        not isinstance(signed_by, str)
        or not _FINGERPRINT.fullmatch(signed_by)
        or not payload
        or signature is None
        # guard: not-a-secret: compares a signature's length with the fixed Ed25519 length
        or len(signature) != report_signature.SIGNATURE_BYTES
        or ("public" in data and (public is None or not report_signature.valid_public(public)))
    ):
        raise Invalid("bad_envelope")
    return {"payload": payload, "signed_by": signed_by, "signature": signature, "public": public}


# --- the payload -------------------------------------------------------------------------------------------------


def _object(value: Any, keys: tuple[str, ...]) -> dict:
    if not isinstance(value, dict):
        raise Invalid("bad_shape")
    if set(value) - set(keys):
        raise Invalid("unknown_field")
    if set(keys) - set(value):
        raise Invalid("missing_field")
    return value


def _list(value: Any, cap: int) -> list:
    if not isinstance(value, list) or len(value) > cap:
        raise Invalid("bad_list")
    return value


def _int(value: Any, low: int, high: int) -> int:
    if type(value) is not int:  # a bool, a float or a string is refused, never converted
        raise Invalid("bad_number")
    if not low <= value <= high:
        raise Invalid("out_of_range")
    return value


def _text(value: Any, pattern: re.Pattern) -> str:
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise Invalid("bad_text")
    return value


def period_start(text: str) -> date:
    match = _PERIOD.fullmatch(text)
    if match is None:
        raise Invalid("bad_text")
    return date(int(match["year"]), int(match["month"]), 1)


def period_last_day(start: date) -> date:
    return start.replace(day=calendar.monthrange(start.year, start.month)[1])


def stamp(text: str) -> datetime:
    if not isinstance(text, str) or not _STAMP.fullmatch(text):
        raise Invalid("bad_time")
    try:
        return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    except ValueError:
        raise Invalid("bad_time") from None


def _day(text: Any, start: date) -> date:
    if not isinstance(text, str) or not _DAY.fullmatch(text):
        raise Invalid("bad_time")
    try:
        day = date.fromisoformat(text)
    except ValueError:
        raise Invalid("bad_time") from None
    if not start <= day <= period_last_day(start):
        raise Invalid("day_outside_period")
    return day


def _currencies(value: Any) -> dict[str, int]:
    exponents: dict[str, int] = {}
    for row in _list(value, MAX_CURRENCIES):
        row = _object(row, ("currency", "exponent"))
        currency = _text(row["currency"], _CURRENCY)
        if currency in exponents:
            raise Invalid("duplicate_row")
        exponents[currency] = _int(row["exponent"], 0, 3)
    return exponents


def _listed(currency: str, exponents: dict) -> str:
    if currency not in exponents:
        raise Invalid("unknown_currency")
    return currency


def _rows(value: Any, cap: int, keys: tuple[str, ...], exponents: dict, start: date | None) -> list[dict]:
    """Rows of ``days``, ``totals`` or ``refunds``: each key checked, each row's identity once."""
    count_key, amount_key = keys[-2], keys[-1]
    rows, seen = [], set()
    for row in _list(value, cap):
        row = _object(row, keys)
        clean = {
            "currency": _listed(_text(row["currency"], _CURRENCY), exponents),
            "method": _text(row["method"], _METHOD),
            count_key: _int(row[count_key], 0, MAX_COUNT),
            amount_key: _int(row[amount_key], 0, MAX_MINOR),
        }
        if start is not None:
            clean = {"day": _day(row["day"], start), **clean}
        identity = (clean.get("day"), clean["currency"], clean["method"])
        if identity in seen:
            raise Invalid("duplicate_row")
        seen.add(identity)
        rows.append(clean)
    return rows


def _check_totals(days: list[dict], totals: list[dict]) -> None:
    """``totals`` must equal the sum of ``days`` exactly, per currency and method (§2.2)."""
    summed: dict[tuple, list[int]] = {}
    for row in days:
        entry = summed.setdefault((row["currency"], row["method"]), [0, 0])
        entry[0] += row["paid_count"]
        entry[1] += row["paid_minor"]
    stated = {(row["currency"], row["method"]): [row["paid_count"], row["paid_minor"]] for row in totals}
    for identity in set(summed) | set(stated):
        if summed.get(identity, [0, 0]) != stated.get(identity, [0, 0]):
            raise Invalid("totals_mismatch")


def parse(payload: bytes) -> dict:
    """The checked report: ``period`` as the month's first day, ``days`` with ``date`` days, every number an int."""
    data = _object(_load(payload), KEYS)
    if data["schema"] != SCHEMA:
        raise Invalid("schema_version")
    if data["tz"] != TZ:
        raise Invalid("bad_tz")
    if not isinstance(data["period"], str):
        raise Invalid("bad_text")
    start = period_start(data["period"])
    exponents = _currencies(data["currencies"])
    days = _rows(data["days"], MAX_DAYS, DAY_KEYS, exponents, start)
    totals = _rows(data["totals"], MAX_CURRENCIES * 50, TOTAL_KEYS, exponents, None)
    _check_totals(days, totals)
    refunds = None
    if data["refunds"] is not None:
        refunds = _rows(data["refunds"], MAX_REFUNDS, REFUND_KEYS, exponents, None)
    enrollments = _object(data["enrollments"], ("purchase", "free", "admin"))
    return {
        "schema": SCHEMA,
        "server": _text(data["server"], _UUID),
        "client": _text(data["client"], _SLUG),
        "period": start,
        "version": _int(data["version"], 1, MAX_VERSION),
        "generated_at": stamp(data["generated_at"]),
        "exponents": exponents,
        "days": days,
        "totals": totals,
        "cancelled_count": _int(data["cancelled_count"], 0, MAX_COUNT),
        "pending_at_close": _int(data["pending_at_close"], 0, MAX_COUNT),
        "enrollments": {key: _int(enrollments[key], 0, MAX_COUNT) for key in ("purchase", "free", "admin")},
        "refunds": refunds,
    }


def stored_totals(report: dict) -> list[dict]:
    """The totals kept on the row: per currency (with its exponent) and method, integers of minor units."""
    return [
        {**row, "exponent": report["exponents"][row["currency"]]}
        for row in sorted(report["totals"], key=lambda r: (r["currency"], r["method"]))
    ]
