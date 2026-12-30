"""Monthly exchange rates, entered by hand (design/finance.md §1.7, §6.3, §7.2, §7.3), PR F8.

A rate says how many ``to_currency`` one ``from_currency`` buys in a month. The panel calls no rate API (decision 18):
a ``finance.manage`` holder types it, with a fresh step-up (purpose ``finance.fx``). A rate is **append-only**: a
change is a new row for the same (month, from, to) and the newest wins; nothing is updated or deleted (the model, its
queryset and database triggers, migration 0014).

**The version.** A write names the rate it replaces (``replaces``: the id of the newest row for that month and pair,
or ``null`` when there is none): a missing ``replaces`` is ``428 version_required``, a different one ``409
stale_version`` (someone entered a rate meanwhile). So two people never overwrite each other unseen.

**The value.** A decimal string (never a JSON number: no float on the way in, design/finance.md §9.5), above zero,
at most 10 significant digits, 10 decimals and 10 digits before the dot (the column). Months up to the current Cairo
month.

Audited ``finance.fx_rate_set`` with the rate's id, the id it replaced, the month and the two currencies: **never the
rate** (§7.3). A refusal (no permission, no step-up) is audited as refused.

Lock order (DEVELOPMENT.md, "Lock order"): the actor (step 1), then a transaction-level advisory lock on the
(month, from, to) key so two writers of one pair queue, then the session (step 3), the step-up, the insert and the
audit event (last).
"""

from __future__ import annotations

import hashlib
import re
from datetime import date
from decimal import Decimal, InvalidOperation

from django.db import connection, transaction
from django.db.models import Q

from accounts import services as accounts
from audit import services as audit
from core.currencies import require_listed
from rbac import services as rbac

from .exceptions import Forbidden, Invalid, StaleVersion, VersionRequired
from .models import CURRENCY, MANAGE, FxRate, Payment
from .server_costs import cairo_today, parse_month

PURPOSE = "finance.fx"  # the step-up purpose (accounts.services.STEP_UP_PURPOSES)
MAX_DIGITS = 10  # significant digits (design/finance.md §1.7)
MAX_PLACES = 10  # the column's decimal places
MAX_WHOLE = Decimal(10) ** 10  # the column holds 10 digits before the dot
NOTE_MAX = 100
CURRENCY_RE = re.compile(CURRENCY)
RATE_RE = re.compile(r"^\d+(\.\d+)?$")
_LOCK_BASE = 734_400  # pg advisory locks of this module: base + a hash of the (month, from, to) key


def newest(rows, month: date, from_currency: str, to_currency: str) -> FxRate | None:
    """The rate in force for the pair in the month: the newest row (``rows`` is a scoped queryset)."""
    return (
        rows.filter(month=month, from_currency=from_currency, to_currency=to_currency)
        .order_by("-created_at", "-id")
        .first()
    )


def _require(permissions: dict) -> None:
    if MANAGE not in permissions:
        raise Forbidden(f"You need the {MANAGE} permission.", "permission_denied")


@audit.refusals("finance.fx_rate_set", target_type="fx_rate")
def may_enter(actor, *, request=None) -> None:
    """Checked by the view before it reads the request: a refused caller gets 403 (audited), never a 400."""
    _require(rbac.effective_permissions(actor))


def parse_rate(value) -> Decimal:
    if not isinstance(value, str) or not RATE_RE.fullmatch(value.strip()):
        raise Invalid("Give the rate as a number written with digits and one dot, e.g. 12.5.", "invalid_rate")
    try:
        rate = Decimal(value.strip())
    except InvalidOperation:
        raise Invalid("Give the rate as a number written with digits and one dot.", "invalid_rate") from None
    if rate <= 0:
        raise Invalid("A rate is above zero.", "invalid_rate")
    _sign, digits, exp = rate.normalize().as_tuple()
    places = max(0, -exp)
    if places > MAX_PLACES or len(digits) > MAX_DIGITS or rate >= MAX_WHOLE:
        raise Invalid(f"A rate has at most {MAX_DIGITS} significant digits and {MAX_PLACES} decimals.", "invalid_rate")
    return rate


def _checked(month, from_currency, to_currency, note) -> tuple[date, str, str, str]:
    try:
        first = parse_month(month if isinstance(month, str) else "")
    except ValueError:
        raise Invalid("Give a month, YYYY-MM.", "invalid_month") from None
    if first > cairo_today().replace(day=1):
        raise Invalid("A rate is entered for this month or an earlier one.", "month_in_future")
    for currency in (from_currency, to_currency):
        if not (isinstance(currency, str) and CURRENCY_RE.fullmatch(currency)):
            raise Invalid("Give an ISO 4217 currency code.", "invalid_currency")
    if from_currency == to_currency:
        raise Invalid("A rate converts between two different currencies.", "same_currency")
    note = note if isinstance(note, str) else ""
    note = note.strip()
    if len(note) > NOTE_MAX:
        raise Invalid(f"The source note is at most {NOTE_MAX} characters.", "note_too_long")
    return first, from_currency, to_currency, note


def _lock(month: date, from_currency: str, to_currency: str) -> None:
    digest = hashlib.sha256(f"{month:%Y-%m}:{from_currency}:{to_currency}".encode()).digest()
    key = _LOCK_BASE + int.from_bytes(digest[:3], "big")
    # guard: unscoped-ok: an advisory lock, no rows read
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", [key])


def _in_the_books(code: str) -> bool:
    """Whether a rate or a payment holds this currency already: its amounts need each month's rate, hidden or not."""
    # guard: unscoped-ok: a yes or no about one ISO code, for the currencies list's exception
    held = FxRate.objects.filter(Q(from_currency=code) | Q(to_currency=code)).exists()
    # guard: unscoped-ok: the same question about payments
    return held or Payment.objects.filter(currency=code).exists()


_MISSING = object()


@audit.refusals("finance.fx_rate_set", target_type="fx_rate")
def set_rate(
    actor, *, month, from_currency, to_currency, rate, source_note="", replaces=_MISSING, request=None
) -> FxRate:
    """A new rate for the month and pair. ``replaces``: the id of the rate it replaces (``None``: there is none)."""
    first, from_currency, to_currency, note = _checked(month, from_currency, to_currency, source_note)
    value = parse_rate(rate)
    with transaction.atomic(), audit.batch():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions)
        if replaces is _MISSING:
            raise VersionRequired("Name the rate this one replaces (null when there is none).", "version_required")
        _lock(first, from_currency, to_currency)
        current = newest(FxRate.objects.for_user(actor, MANAGE), first, from_currency, to_currency)
        held = str(current.pk) if current is not None else None
        if (str(replaces) if replaces is not None else None) != held:
            error = StaleVersion()
            error.extra = {"replaces": held}
            raise error
        if current is None:  # correcting the pair's rate is never refused, even if a currency of it is hidden now
            for code, field in ((from_currency, "from_currency"), (to_currency, "to_currency")):
                require_listed(code, field, kept=code if _in_the_books(code) else None)
        rbac.require_session(actor, request)
        accounts.require_step_up(getattr(request, "staff_session", None), PURPOSE)
        row = FxRate.objects.create(
            month=first,
            from_currency=from_currency,
            to_currency=to_currency,
            rate=value,
            entered_by=actor,
            source_note=note,
        )
        audit.record(
            "finance.fx_rate_set",
            actor=actor,
            target_type="fx_rate",
            target_id=row.pk,
            request=request,
            # ids, the month and the currencies only: never the rate (design/finance.md §7.3)
            details={
                "fx_rate_id": str(row.pk),
                "replaced_id": held,
                "month": f"{first:%Y-%m}",
                "from_currency": from_currency,
                "to_currency": to_currency,
            },
        )
    return row
