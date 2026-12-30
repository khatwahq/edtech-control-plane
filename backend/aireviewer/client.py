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
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from urllib.parse import urlsplit

URL_ENV = "AI_REVIEWER_BASE_URL"
KEY_ENV = "AI_REVIEWER_ADMIN_KEY"
TIMEOUT_SECONDS = 8  # two calls still fit inside gunicorn's 30 s
SETTINGS_TIMEOUT_SECONDS = 20  # up to 15 s with a new model's check; with the read before it, inside gunicorn's 30 s
TEST_TIMEOUT_SECONDS = 20  # the service itself waits up to 10 s for the provider; still inside gunicorn's 30 s
MAX_BODY = 1024 * 1024
MAX_CLOCK_SKEW = timedelta(days=1)  # a report "as of" a time further from ours is not one
MAX_WHOLE = 2**63 - 1
# printable ASCII without spaces: anything else is refused BEFORE http.client, whose header check quotes the value
_ADMIN_KEY = re.compile(r"[\x21-\x7e]{16,255}")
_HOST = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?")
_ISSUED_KEY = re.compile(r"[\x21-\x7e]{20,255}")

NOT_CONFIGURED, NETWORK, UNAUTHORIZED, NOT_FOUND, CONFLICT, REJECTED, BAD_RESPONSE, TOO_SOON = (
    "not_configured",
    "network",
    "unauthorized",
    "not_found",
    "conflict",
    "rejected",
    "bad_response",
    "too_soon",
)

TENANT_STATUSES = ("active", "suspended")
REQUEST_STATUSES = ("pending", "approved", "rejected")
PROVIDER_IDS = ("azure_speech", "anthropic", "deepseek", "openai")
FEEDBACK_IDS = PROVIDER_IDS[1:]  # those that write the feedback
OPTIONAL_IDS = ("openai",)  # the service names it only once it is set up; until then no screen shows it
PROVIDER_ROLES = ("primary", "fallback", "off")  # off: the service's settings never call it
TIERS = ("F0", "S0")  # Azure: free, paid
# the service's fixed codes; anything else becomes "error", so no text of its answer reaches the screen
ERROR_CODES = frozenset(
    {
        "timeout",
        "network",
        "auth",
        "no_credit",
        "not_found",
        "rate_limited",
        "server_error",
        "rejected",
        "bad_reply",
        "refused",
        "error",
    }
)
# The service's own runtime settings. One whose name is not here is never shown, changed or named in an error: nobody
# has said yet whether it is a price.
_PRICE_PARTS = ("price_input", "price_output", "price_cached_input", "price_cache_write")
PRICE_SETTINGS = (
    "azure.price_per_hour",
    "azure.prosody_extra_per_hour",
    *(f"feedback.{provider}.{part}" for provider in FEEDBACK_IDS for part in _PRICE_PARTS),
)
SETTING_NAMES = (
    "service.state",
    "service.message",
    "service.concurrency",
    "recording.max_seconds",
    "azure.tier",
    "azure.free_guard_minutes",
    "feedback.chain",
    "feedback.max_characters",
    "feedback.explained_words",
    *(f"feedback.{provider}.model" for provider in FEEDBACK_IDS),
    *PRICE_SETTINGS,
)
SETTING_TYPES = ("integer", "choice", "text", "list")
SETTING_SOURCES = ("panel", "env")
STALE_VERSION, PROVIDER_NOT_CONFIGURED, MODEL_NOT_WORKING, TOO_MANY_CHECKS, INVALID_SETTINGS = (
    "stale_version",
    "provider_not_configured",
    "model_not_working",
    "too_many_checks",
    "invalid_settings",
)
# the codes a refused change may carry, by the status they come with
_REFUSAL_CODES = {409: (STALE_VERSION, PROVIDER_NOT_CONFIGURED, MODEL_NOT_WORKING), 429: (TOO_MANY_CHECKS,)}
SETTING_ERRORS = (
    "unknown_setting",
    "wrong_type",
    "out_of_range",
    "not_a_choice",
    "repeated",
    "too_long",
    "not_arabic",
    "required",
)
MAX_SETTING_TEXT = 500
MAX_SETTING_ITEMS = 20
_ITEM = re.compile(r"[A-Za-z0-9_.:-]{1,64}")
_PACK_ID = re.compile(r"[A-Za-z0-9_.:-]{1,64}")
_CODE = re.compile(r"[a-z0-9_]{1,64}")
_AMOUNT = re.compile(r"-?[0-9]{1,12}(\.[0-9]{1,12})?")
_LAST4 = re.compile(r"[\x21-\x7e]{4}")


class ServiceError(Exception):
    """A failed call. Its text is the fixed code only. ``sent`` is False when nothing left the panel."""

    def __init__(self, code: str, *, sent: bool = True):
        super().__init__(code)
        self.code = code
        self.sent = sent


class SettingsRefused(ServiceError):
    """The service refused a change of its settings and saved nothing. ``settings``: the names it is about;
    ``errors``: name -> code. Only names and codes the panel knows."""

    def __init__(self, code: str, settings: tuple[str, ...] = (), errors: dict[str, str] | None = None):
        super().__init__(code)
        self.settings = settings
        self.errors = errors or {}


@dataclass(frozen=True)
class Tenant:
    id: uuid.UUID
    slug: str
    name: str
    status: str
    cycle_day: int
    pool_ms: int
    default_student_ms: int
    prosody_enabled: bool | None  # intonation and rhythm scored too, at a higher rate; None: an older service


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
    pack_id: str | None  # what the client asked for, and the price it saw; null when it asked for bare minutes
    price_minor: int | None
    currency: str | None


@dataclass(frozen=True)
class Pack:
    id: str
    minutes: int
    price_minor: int


@dataclass(frozen=True)
class Packs:
    version: int  # of the whole list; 0: none stored yet
    currency: str
    packs: tuple[Pack, ...]


@dataclass(frozen=True)
class CycleUsage:
    """One tenant's one cycle in the usage report."""

    tenant_id: uuid.UUID
    cycle_start: date
    attempts: int
    billed_ms: int
    pool_ms: int
    extra_ms: int
    grant_ms: int
    cost_micro_usd: int
    pack_amount_minor: int
    currency: str

    @property
    def limit_ms(self) -> int:
        return self.pool_ms + self.extra_ms + self.grant_ms


@dataclass(frozen=True)
class TenantCost:
    """What one tenant's attempts of the asked days cost us, by provider. ``unsplit``: recorded before the service
    kept the parts, so no provider can be named."""

    tenant_id: uuid.UUID
    attempts: int
    billed_ms: int
    speech_micro_usd: int
    feedback: dict[str, int]
    unsplit_micro_usd: int
    cost_micro_usd: int
    # the teachers' recordings: inside the two sums above, and never in ``attempts``. An older service has none
    references: int = 0
    references_billed_ms: int = 0
    references_cost_micro_usd: int = 0


@dataclass(frozen=True)
class ProviderSpend:
    """What the service charged itself for one provider. ``total``: since its first call; it only grows."""

    total_micro_usd: int
    first_day: date | None
    days: dict[date, int]  # only days with spend
    balance_micro: int | None = None  # what the provider itself says is left (USD); None: it has no such answer
    balance_read_at: datetime | None = None


@dataclass(frozen=True)
class SpendReport:
    as_of: datetime
    unsplit_micro_usd: int  # charged before the service kept the parts: no provider can be named
    providers: dict[str, ProviderSpend]  # without one whose row could not be read


@dataclass(frozen=True)
class FreeTier:
    """Azure's free audio of this calendar month (UTC), in milliseconds."""

    used_ms: int  # reserved minutes included
    guard_ms: int  # where the service stops using it
    cap_ms: int  # what Microsoft allows
    throttled_24h: int  # 429 answers in the last 24 hours
    error_code: str | None = None  # why the free key's last call failed; None: it works, or an older service
    error_at: datetime | None = None


@dataclass(frozen=True)
class Provider:
    id: str
    configured: bool
    key_last4: str | None
    role: str
    region: str | None
    model: str | None
    prosody: bool | None
    last_ok_at: datetime | None
    last_error_at: datetime | None
    last_error_code: str | None
    # the service's own rates and limits, for the screen; None: it does not say
    price_micro_per_hour: int | None = None
    prosody_extra_micro_per_hour: int | None = None
    prosody_locales: tuple[str, ...] | None = None
    tier: str | None = None  # azure_speech only: the one in use now
    tier_setting: str | None = None
    free: FreeTier | None = None  # None: no free tier is set up, an older service, or not free_readable
    free_readable: bool = True
    waiting: int | None = None  # recordings the provider could not take yet, for any reason; None: it does not say
    waiting_since: datetime | None = None  # when the oldest of them came in
    waiting_readable: bool = True


@dataclass(frozen=True)
class ProviderTest:
    ok: bool
    code: str | None
    checked_at: datetime


SettingValue = int | str | tuple[str, ...] | None


@dataclass(frozen=True)
class Setting:
    name: str
    value: SettingValue  # in use now
    default: SettingValue  # from the service's own server
    source: str
    problem: str | None  # why the stored value cannot be used
    owner_only: bool
    type: str
    unit: str | None
    min: int | None
    max: int | None
    choices: tuple[str, ...] | None


@dataclass(frozen=True)
class ServiceSettings:
    version: int  # 0: nothing was ever changed
    changed_at: datetime | None
    changed_by: str | None  # the panel's opaque id of the person
    settings: dict[str, Setting]
    incomplete: bool  # the service has a setting the panel does not know or cannot read


@dataclass(frozen=True)
class SettingChange:
    name: str
    before: SettingValue  # None: the service's default
    after: SettingValue


@dataclass(frozen=True)
class SettingsVersion:
    version: int
    changed_at: datetime
    changed_by: str
    changes: tuple[SettingChange, ...]
    incomplete: bool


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


def _request(
    method: str,
    path: str,
    body: dict | None = None,
    *,
    expect: int = 200,
    timeout: int = TIMEOUT_SECONDS,
    refusal=None,
):
    """``refusal(status, data)``: for a route whose 409, 422 and 429 say more than their status; the error to raise,
    or None for the usual one."""
    host, port, admin_key = _config()
    headers = {"Accept": "application/json", "User-Agent": "control-plane", "X-Admin-Key": admin_key}
    payload = None
    if body is not None:
        payload = json.dumps(body).encode("ascii")
        headers["Content-Type"] = "application/json"
    connection = http.client.HTTPSConnection(host, port, timeout=timeout, context=ssl.create_default_context())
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
    if refusal is not None and status in (409, 422, 429) and (refused := refusal(status, data)) is not None:
        raise refused
    if status == 409:
        raise ServiceError(CONFLICT)
    if status == 422:
        raise ServiceError(REJECTED)
    if status == 429:
        raise ServiceError(TOO_SOON)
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
        prosody_enabled=_maybe(_yes_no, row.get("prosody_enabled")),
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


def _micro(value) -> int:
    """A decimal string of US dollars as whole millionths; a part of a millionth is dropped."""
    if not isinstance(value, str) or not _AMOUNT.fullmatch(value):
        raise ValueError("amount")
    return int(Decimal(value) * 1_000_000)


def _aware_moment(value) -> datetime:
    moment = _moment(value)
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _own_balance(value) -> tuple[int, datetime] | None:
    """What the provider says is left, and when. It is information only, so one that cannot be read is no balance and
    never spoils the report; nor is one in another currency, because nothing is converted here."""
    try:
        return (_micro(value["amount"]), _aware_moment(value["read_at"])) if value["currency"] == "USD" else None
    except (KeyError, TypeError, ValueError, OverflowError):
        return None


def _spend(row: dict) -> ProviderSpend:
    days = {_day(d["day"]): _whole(d["micro_usd"]) for d in _rows(row["days"])}
    balance = _own_balance(row.get("balance"))
    return ProviderSpend(
        total_micro_usd=_whole(row["total_micro_usd"]),
        first_day=_maybe(_day, row["first_day"]),
        days=days,
        balance_micro=balance[0] if balance else None,
        balance_read_at=balance[1] if balance else None,
    )


def _spend_report(data: dict) -> SpendReport:
    """A provider whose row cannot be read is left out, and one the panel does not know is not looked at: neither
    takes the others down with it."""
    providers = {}
    for row in _rows(data["providers"]):
        name = row.get("id") if isinstance(row, dict) else None
        if name in PROVIDER_IDS:
            try:
                providers[name] = _spend(row)
            except (KeyError, TypeError, ValueError, AttributeError):
                continue
    as_of = _aware_moment(data["as_of"])
    if not providers or abs(as_of - datetime.now(UTC)) > MAX_CLOCK_SKEW:
        raise ValueError("report")
    return SpendReport(as_of, _whole(data["unsplit_total_micro_usd"]), providers)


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
        pack_id=_maybe(_pack_id, row.get("pack_id")),
        price_minor=_maybe(_whole, row.get("price_minor")),
        currency=_maybe(_usd, row.get("currency")),
    )


def _pack_id(value) -> str:
    if not isinstance(value, str) or not _PACK_ID.fullmatch(value):
        raise ValueError("pack id")
    return value


def _usd(value) -> str:
    return _one_of(value, ("USD",))


def _yes_no(value) -> bool:
    if type(value) is not bool:
        raise ValueError("boolean")
    return value


def _code(value) -> str:
    if not isinstance(value, str) or not _CODE.fullmatch(value):
        raise ValueError("code")
    return value


def known_code(code: str | None) -> str | None:
    return code if code is None or code in ERROR_CODES else "error"


def _last4(value) -> str:
    # exactly four characters: a service that sent more would be sending the key
    if not isinstance(value, str) or not _LAST4.fullmatch(value):
        raise ValueError("last four")
    return value


def _rows(value) -> list:
    if not isinstance(value, list):
        raise ValueError("list")
    return value


def _packs(row: dict) -> Packs:
    packs = tuple(
        Pack(id=_pack_id(p["id"]), minutes=_whole(p["minutes"]), price_minor=_whole(p["price_minor"]))
        for p in _rows(row["packs"])
    )
    return Packs(version=_whole(row["version"]), currency=_usd(row["currency"]), packs=packs)


def _cycle_usage(row: dict) -> CycleUsage:
    whole = ("attempts", "billed_ms", "pool_ms", "extra_ms", "grant_ms", "cost_micro_usd", "pack_amount_minor")
    return CycleUsage(
        tenant_id=_uuid(row["tenant_id"]),
        cycle_start=_day(row["cycle_start"]),
        currency=_usd(row["currency"]),
        **{name: _whole(row[name]) for name in whole},
    )


def _tenant_cost(row: dict) -> TenantCost:
    feedback = {
        # any name (``template``, or one the panel does not know yet): its cost counts, and one new name must not take
        # the whole report down
        _code(part["provider"]): _whole(part["micro_usd"])
        for part in _rows(row["feedback"])
    }
    references = row.get("references", {"count": 0, "billed_ms": 0, "cost_micro_usd": 0})
    cost = TenantCost(
        tenant_id=_uuid(row["tenant_id"]),
        attempts=_whole(row["attempts"]),
        billed_ms=_whole(row["billed_ms"]),
        speech_micro_usd=_whole(row["speech_micro_usd"]),
        feedback=feedback,
        unsplit_micro_usd=_whole(row.get("unsplit_micro_usd", 0)),
        cost_micro_usd=_whole(row["cost_micro_usd"]),
        references=_whole(references["count"]),
        references_billed_ms=_whole(references["billed_ms"]),
        references_cost_micro_usd=_whole(references["cost_micro_usd"]),
    )
    if cost.references_billed_ms > cost.billed_ms or cost.references_cost_micro_usd > cost.cost_micro_usd:
        raise ValueError("a part is more than its whole")
    if cost.speech_micro_usd + sum(feedback.values()) + cost.unsplit_micro_usd != cost.cost_micro_usd:
        raise ValueError("the parts do not add up")
    return cost


def _loose(parse, value):
    """For what is shown and nothing more: a value that cannot be read is None, and spoils nothing else."""
    try:
        return _maybe(parse, value)
    except (KeyError, ValueError, TypeError, OverflowError):
        return None


def _free_tier(row: dict) -> tuple[FreeTier | None, bool]:
    """The free tier, and whether the answer about it could be read (no free tier at all can be)."""
    values = [row.get(name) for name in ("free_used_ms", "free_guard_ms", "free_cap_ms", "throttled_24h")]
    if None in values:
        return None, True
    try:
        numbers = [_whole(value) for value in values]
    except ValueError:
        return None, False
    code, moment = _loose(_code, row.get("free_error_code")), _loose(_moment, row.get("free_error_at"))
    if code is None and row.get("free_error_code") is not None:
        code = "error"
    return FreeTier(*numbers, error_code=code, error_at=moment), True


def _provider(row: dict) -> Provider:
    free, readable = _free_tier(row)
    waiting = _loose(_whole, row.get("waiting"))
    return Provider(
        id=_one_of(row["id"], PROVIDER_IDS),
        configured=_yes_no(row["configured"]),
        key_last4=_maybe(_last4, row["key_last4"]),
        role=_one_of(row["role"], PROVIDER_ROLES),
        region=_maybe(lambda v: _text(v, 64), row["region"]),
        model=_maybe(lambda v: _text(v, 100), row["model"]),
        prosody=_maybe(_yes_no, row["prosody"]),
        last_ok_at=_maybe(_moment, row["last_ok_at"]),
        last_error_at=_maybe(_moment, row["last_error_at"]),
        last_error_code=_maybe(_code, row["last_error_code"]),
        price_micro_per_hour=_maybe(_whole, row.get("price_micro_usd_per_hour")),
        prosody_extra_micro_per_hour=_maybe(_whole, row.get("prosody_extra_micro_usd_per_hour")),
        prosody_locales=_maybe(lambda v: tuple(_text(code, 20) for code in _rows(v)), row.get("prosody_locales")),
        tier=_loose(lambda v: _one_of(v, TIERS), row.get("tier")),
        tier_setting=_loose(lambda v: _one_of(v, (*TIERS, "auto")), row.get("tier_setting")),
        free=free,
        free_readable=readable,
        waiting=waiting,
        waiting_readable=waiting is not None or row.get("waiting") is None,
        waiting_since=_loose(_aware_moment, row.get("waiting_since")),
    )


def _provider_test(row: dict) -> ProviderTest:
    return ProviderTest(ok=_yes_no(row["ok"]), code=_maybe(_code, row["code"]), checked_at=_moment(row["checked_at"]))


def _setting_value(value) -> SettingValue:
    if value is None:
        return None
    if isinstance(value, str):
        return _text(value, MAX_SETTING_TEXT)
    return _items(value) if isinstance(value, list) else _whole(value)


def _items(value) -> tuple[str, ...]:
    if len(_rows(value)) > MAX_SETTING_ITEMS or not all(isinstance(v, str) and _ITEM.fullmatch(v) for v in value):
        raise ValueError("items")
    return tuple(value)


def _setting(name: str, row: dict) -> Setting:
    kind = _one_of(row["type"], SETTING_TYPES)
    choices = _maybe(_items, row["choices"])
    parse = {"integer": _whole, "list": _items}.get(kind, lambda v: _text(v, MAX_SETTING_TEXT))
    value, default = parse(row["value"]), parse(row["default"])
    if kind == "choice" and not {value, default} <= set(choices or ()):
        raise ValueError("choice")
    problem = _maybe(_code, row["problem"])
    return Setting(
        name=name,
        value=value,
        default=default,
        source=_one_of(row["source"], SETTING_SOURCES),
        problem=problem if problem is None or problem in SETTING_ERRORS else "error",
        owner_only=_yes_no(row["owner_only"]),
        type=kind,
        unit=_maybe(_code, row["unit"]),
        min=_maybe(_whole, row["min"]),
        max=_maybe(_whole, row["max"]),
        choices=choices,
    )


def _service_settings(row: dict) -> ServiceSettings:
    """A setting the panel does not know, or cannot read, is left out and hides none of the others."""
    given = row["settings"]
    if not isinstance(given, dict):
        raise ValueError("settings")
    found = {}
    for name in SETTING_NAMES:
        if name in given:
            try:
                found[name] = _setting(name, given[name])
            except (KeyError, TypeError, ValueError):
                continue
    if not found:
        raise ValueError("settings")
    return ServiceSettings(
        version=_whole(row["version"]),
        changed_at=_maybe(_aware_moment, row["changed_at"]),
        changed_by=_maybe(lambda v: _text(v, 128), row["changed_by"]),
        settings=found,
        incomplete=len(found) < len(given),
    )


def _settings_version(row: dict) -> SettingsVersion:
    given = _rows(row["changes"])
    changes = []
    for change in given:
        name = change["name"]
        if name in SETTING_NAMES:
            try:
                before, after = _setting_value(change["before"]), _setting_value(change["after"])
            except ValueError:
                continue
            changes.append(SettingChange(name, before, after))
    return SettingsVersion(
        version=_whole(row["version"]),
        changed_at=_aware_moment(row["changed_at"]),
        changed_by=_text(row["changed_by"], 128),
        changes=tuple(changes),
        incomplete=len(changes) < len(given),
    )


def _settings_refusal(status: int, data: bytes) -> SettingsRefused | None:
    """The fixed codes and setting names inside a refused change, and never any other text of the answer. None: it
    holds no code the panel knows."""
    try:
        answer = json.loads(data.decode("utf-8")) if len(data) <= MAX_BODY else None
    except (UnicodeDecodeError, ValueError, RecursionError):
        return None
    if not isinstance(answer, dict):
        return None
    if status == 422:
        given = answer.get("errors")
        errors = {
            name: code if code in SETTING_ERRORS else "error"
            for name, code in (given.items() if isinstance(given, dict) else ())
            if name in SETTING_NAMES
        }
        return SettingsRefused(INVALID_SETTINGS, errors=errors) if errors else None
    code, names = answer.get("code"), answer.get("settings")
    if code not in _REFUSAL_CODES[status]:
        return None
    given = names if isinstance(names, list) else []
    return SettingsRefused(code, tuple(name for name in SETTING_NAMES if name in given))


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


def update_tenant(tenant_id: uuid.UUID, body: dict, *, changed_by: str) -> Tenant:
    """``changed_by``: the panel's opaque id of the person. The service keeps it with every change and refuses an edit
    without one, so it is asked for here and no caller can leave it out."""
    path = f"/admin/tenants/{uuid.UUID(str(tenant_id))}"
    return _parse(_tenant, _request("PATCH", path, {**body, "changed_by": changed_by}))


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


def decide_extra_request(request_id: uuid.UUID, decision: str, body: dict) -> ExtraRequest:
    """``body``: ``decided_by`` (the panel's opaque id of the person) and, to approve, ``expected_cycle_start``: 409
    if the tenant's cycle has moved since the panel read it."""
    action = _one_of(decision, ("approve", "reject"))
    return _parse(_extra, _request("POST", f"/admin/extra-requests/{uuid.UUID(str(request_id))}/{action}", body))


def get_packs(tenant_id: uuid.UUID) -> Packs:
    return _parse(_packs, _request("GET", f"/admin/tenants/{uuid.UUID(str(tenant_id))}/packs"))


def put_packs(tenant_id: uuid.UUID, body: dict) -> Packs:
    """Replaces the whole list; ``version`` in ``body`` is the one being replaced (409 if it moved)."""
    return _parse(_packs, _request("PUT", f"/admin/tenants/{uuid.UUID(str(tenant_id))}/packs", body))


def usage_report(first: date, last: date) -> list[CycleUsage]:
    """Every tenant's cycles that start in ``first``..``last`` (at most 400 days) and have usage or added minutes."""
    data = _request("GET", f"/admin/reports/usage?from={first.isoformat()}&to={last.isoformat()}")
    return _parse_list(_cycle_usage, _parse(lambda row: row["rows"], data))


def cost_report(first: date | None, last: date) -> list[TenantCost]:
    """What each tenant's attempts of the days ``first``..``last`` (Cairo, both included) cost; ``first`` None: from
    the beginning. A service without this route answers 404."""
    since = f"from={first.isoformat()}&" if first is not None else ""
    data = _request("GET", f"/admin/reports/costs?{since}to={last.isoformat()}&tz=Africa/Cairo")
    return _parse_list(_tenant_cost, _parse(lambda row: row["rows"], data))


def provider_spend(first: date, last: date) -> SpendReport:
    """What each provider cost, in all and on each day of ``first``..``last`` (Cairo, both included), from one reading
    of the service's ledger. An older service answers 404."""
    path = f"/admin/reports/provider-spend?from={first.isoformat()}&to={last.isoformat()}&tz=Africa/Cairo"
    return _parse(_spend_report, _request("GET", path))


def list_providers() -> list[Provider]:
    """The providers the panel knows. A newer one, or a row that cannot be read, is left out and hides none of the
    others."""
    rows = _parse(lambda row: _rows(row["providers"]), _request("GET", "/admin/providers"))
    known = [row for row in rows if isinstance(row, dict) and row.get("id") in PROVIDER_IDS]
    found = []
    for row in known:
        try:
            found.append(_parse(_provider, row))
        except ServiceError:
            continue
    if rows and not found:
        raise ServiceError(BAD_RESPONSE)
    return found


def test_provider(provider_id: str) -> ProviderTest:
    """One small real call to the provider, made by the service."""
    path = f"/admin/providers/{_one_of(provider_id, PROVIDER_IDS)}/test"
    return _parse(_provider_test, _request("POST", path, {}, timeout=TEST_TIMEOUT_SECONDS))


def get_settings() -> ServiceSettings:
    """What the panel can change while the service runs. An older service answers 404."""
    return _parse(_service_settings, _request("GET", "/admin/settings"))


def update_settings(version: int, changes: dict, *, changed_by: str) -> ServiceSettings:
    """Saves all of ``changes`` (null: back to the service's default) on ``version``, or none of them
    (:class:`SettingsRefused`). A new model is tried with one real call by the service first."""
    body = {"version": version, "changed_by": changed_by, "changes": changes}
    answer = _request("PATCH", "/admin/settings", body, timeout=SETTINGS_TIMEOUT_SECONDS, refusal=_settings_refusal)
    return _parse(_service_settings, answer)


def settings_history(before: int | None, limit: int) -> list[SettingsVersion]:
    """The changes, newest first, below version ``before``. An older service answers 404."""
    older = f"before={_whole(before)}&" if before is not None else ""
    data = _request("GET", f"/admin/settings/history?{older}limit={_whole(limit)}")
    rows = _parse_list(_settings_version, _parse(lambda row: row["changes"], data))
    versions = [row.version for row in rows]
    if (
        len(rows) > limit
        or versions != sorted(set(versions), reverse=True)
        or (before and max(versions, default=0) >= before)
    ):
        raise ServiceError(BAD_RESPONSE)
    return rows
