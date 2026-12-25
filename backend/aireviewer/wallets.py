"""The wallets of the prepaid providers (owner, 25 Dec): what is left at each and how many days it lasts.

**Remaining** = the balance last reconciled + the top-ups counted since - what the service charged since. "Since" is
no time: a reconcile keeps the service's lifetime total for the provider, read in the same request, and the difference
of two totals is the spend. So a call at the very moment of a reconcile is counted once. Before the first reconcile it
is all top-ups - the lifetime total.

It is null, with a ``reason``, when it cannot be said: no entry yet (``not_set_up``); more spent than was ever topped
up, or spend that names no provider, and never reconciled (``reconcile_first``); a lifetime total lower than the one
kept, so the service's ledger is another (``reconcile_again``); a service without this report (``not_reported``) or one
that never answered (``unavailable``).

**A top-up** is one expense under the Khatwa AI service and one entry, in one transaction. One dated before the last
reconcile's day is in that balance already; on the same day the person says whether it is. Reversing the expense takes
it back.

**Days left** = remaining / the average of today and the six days before it, over the time really gone (from the
provider's first day of spend if that is later, a day at least). With no spend there is no such number.

**When the service does not answer** the last good reading is shown with its time (``stale``), all figures as of then.
It opens and resolves no alert and is never used for a reconcile.

**The alert** (``aireviewer.wallet_low``, Owners only, no amounts): one per provider. A warning below WARNING_DAYS, it
becomes critical below URGENT_DAYS or with nothing left, and is resolved when neither holds. Checked after each read
and by the hourly ``aireviewer_usage_snapshot``, both in ``web`` (decision 52).

Lock order (DEVELOPMENT.md): the actor (step 1), the wallet's advisory lock, then the vendor and the rest of a new
expense, or the session (step 3) or the alert (step 2d); the audit events last. No lock is held while the service is
called."""

from __future__ import annotations

import logging
from datetime import datetime, time, timedelta

from django.core.cache import cache
from django.db import connection, transaction
from django.utils import timezone

from accounts import services as accounts
from audit import services as audit
from core.periods import month_of
from expenses import services as expenses
from expenses.models import MANAGE as EXPENSES_MANAGE
from expenses.models import Expense, Service
from notifications import services as alerts
from notifications.models import OWNERS, Severity, Subject
from rbac import services as rbac

from . import client as service
from .exceptions import Conflict, Forbidden, Invalid, NotFound, StaleVersion, VersionRequired
from .models import COSTS, MANAGE, PREPAID, AiWalletEntry
from .providers import NAMES, SCREEN
from .services import TENANT_PURPOSE, _failed, _require, _require_enabled

logger = logging.getLogger(__name__)

LOW_KIND = "aireviewer.wallet_low"
WARNING_DAYS, URGENT_DAYS = 7, 3
WINDOW_DAYS = 7
DAY_SECONDS = 24 * 60 * 60
MICRO_PER_CENT = 10_000
HISTORY = 100
_LOCK_BASE = 734_520  # pg advisory locks: base + the provider's place in PREPAID
_LAST_READING = "aireviewer.provider_spend.v1"
_KEEP_SECONDS = 30 * DAY_SECONDS

NOT_SET_UP, RECONCILE_FIRST, RECONCILE_AGAIN = "not_set_up", "reconcile_first", "reconcile_again"
NOT_REPORTED, UNAVAILABLE = "not_reported", "unavailable"
OK, LOW, URGENT = "ok", "low", "urgent"
NO_SPEND = "no_spend"
Kind = AiWalletEntry.Kind


# --- the service's reading ------------------------------------------------------------------------------------------


def _read() -> service.SpendReport:
    today = timezone.localdate()
    first = min(month_of(today), today - timedelta(days=WINDOW_DAYS - 1))
    report = service.provider_spend(first, today)
    cache.set(_LAST_READING, report, _KEEP_SECONDS)
    return report


def _reading() -> tuple[service.SpendReport | None, str | None]:
    """The report now, or the last good one with the reason it is not new; ``(None, reason)`` when there is none."""
    try:
        return _read(), None
    except service.ServiceError as exc:
        # guard: not-a-secret: compares the service client's fixed error code
        reason = NOT_REPORTED if exc.code == service.NOT_FOUND else UNAVAILABLE
    return cache.get(_LAST_READING), reason


# --- arithmetic -----------------------------------------------------------------------------------------------------


def _entries(rows, provider: str) -> list[AiWalletEntry]:
    """The entries from the last reconcile on (all, before the first one), oldest first."""
    rows = rows.filter(provider=provider)
    last = rows.filter(kind=Kind.RECONCILE).order_by("-version").first()
    return list(rows.filter(version__gte=last.version if last else 1).order_by("version"))


def _taken_back(entries) -> set:
    """The ids of the top-ups whose expense was reversed."""
    topups = {entry.expense_id: entry.pk for entry in entries if entry.expense_id}
    # guard: unscoped-ok: only whether the wallet's own expenses were reversed; no expense is shown
    undone = Expense.objects.filter(reverses__in=list(topups)).values_list("reverses_id", flat=True)
    return {topups[pk] for pk in undone}


def _remaining(entries, spend: service.ProviderSpend, unsplit: int) -> tuple[int | None, str | None]:
    undone = _taken_back(entries)
    added = sum(e.credit_micro for e in entries if e.kind == Kind.TOPUP and not e.in_balance and e.pk not in undone)
    base = entries[0] if entries and entries[0].kind == Kind.RECONCILE else None
    if base is not None:
        if spend.total_micro_usd < base.total_micro:
            return None, RECONCILE_AGAIN
        return base.balance_micro + added - (spend.total_micro_usd - base.total_micro), None
    if not added:
        return None, NOT_SET_UP
    if unsplit or spend.total_micro_usd > added:
        return None, RECONCILE_FIRST
    return added - spend.total_micro_usd, None


def _window(spend: service.ProviderSpend, as_of: datetime) -> tuple[int, int]:
    """What the last seven days cost, and the seconds of them that have gone."""
    today = timezone.localdate(as_of)
    first = today - timedelta(days=WINDOW_DAYS - 1)
    cost = sum(micro for day, micro in spend.days.items() if first <= day <= today)
    start = max(first, spend.first_day or first)
    midnight = timezone.make_aware(datetime.combine(start, time.min))
    return cost, max(int((as_of - midnight).total_seconds()), DAY_SECONDS)


def _days_left(remaining: int, cost: int, seconds: int) -> int | None:
    """Whole days, rounded down; None when nothing was spent."""
    if remaining <= 0:
        return 0
    return remaining * seconds // (cost * DAY_SECONDS) if cost else None


def _level(remaining: int | None, days: int | None) -> str | None:
    if remaining is None:
        return None
    if remaining <= 0 or (days is not None and days < URGENT_DAYS):
        return URGENT
    return LOW if days is not None and days < WARNING_DAYS else OK


# --- reading --------------------------------------------------------------------------------------------------------


def _entry_data(entry: AiWalletEntry, undone: set) -> dict:
    data = {
        "id": str(entry.pk),
        "kind": entry.kind,
        "version": entry.version,
        "recorded_at": entry.created_at,
        "recorded_by": str(entry.created_by_id),
        "recorded_by_name": entry.created_by.name,
    }
    if entry.kind == Kind.TOPUP:
        return {
            **data,
            "credit_micro": entry.credit_micro,
            "paid_on": entry.paid_on,
            "in_balance": entry.in_balance,
            "reversed": entry.pk in undone,
            "expense": {"id": str(entry.expense_id), "number": entry.expense.number},
        }
    known = entry.expected_micro is not None
    return {
        **data,
        "balance_micro": entry.balance_micro,
        "expected_micro": entry.expected_micro,
        "difference_micro": entry.balance_micro - entry.expected_micro if known else None,
    }


def _wallet(rows, name: str, report: service.SpendReport | None, why: str | None) -> dict:
    spend = report.providers[name] if report else None
    today = timezone.localdate(report.as_of) if report else None
    data = {
        "id": name,
        "prepaid": name in PREPAID,
        "spend_today_micro": spend.days.get(today, 0) if spend else None,
        "spend_month_micro": sum(v for day, v in spend.days.items() if month_of(day) == month_of(today))
        if spend
        else None,
    }
    if name not in PREPAID:
        return data
    entries = _entries(rows, name)
    remaining, reason = _remaining(entries, spend, report.unsplit_micro_usd) if spend else (None, why)
    if spend is None and not entries:
        reason = NOT_SET_UP
    cost, seconds = _window(spend, report.as_of) if spend else (0, DAY_SECONDS)
    days = _days_left(remaining, cost, seconds) if remaining is not None else None
    newest = rows.filter(provider=name).select_related("expense", "created_by").order_by("-version")
    # the last one that still stands: a mistake taken back is not the last top-up
    topup = newest.filter(kind=Kind.TOPUP, expense__reversed_by__isnull=True).first()
    reconcile = newest.filter(kind=Kind.RECONCILE).first()
    return {
        **data,
        "remaining_micro": remaining,
        "reason": reason,
        "average_day_micro": cost * DAY_SECONDS // seconds if spend else None,
        "days_left": days,
        "days_left_reason": NO_SPEND if remaining is not None and days is None else None,
        "level": _level(remaining, days),
        "last_topup": _entry_data(topup, set()) if topup else None,
        "last_reconcile": _entry_data(reconcile, set()) if reconcile else None,
        "vendor": str(topup.expense.vendor_id) if topup else None,  # what the next top-up starts with
        "provider_balance_micro": spend.balance_micro if spend else None,
        "provider_balance_read_at": spend.balance_read_at if spend else None,
        "version": entries[-1].version if entries else 0,
    }


def overview(actor) -> dict:
    """Every provider's spend, and the wallet of each prepaid one."""
    _require(actor, COSTS)
    _require_enabled()
    report, why = _reading()
    if why is None:
        check_quietly(report)
    rows = AiWalletEntry.objects.for_user(actor, COSTS)
    return {
        "enabled": True,
        "as_of": report.as_of if report else None,
        "stale": why is not None,
        "stale_reason": why,
        "warning_days": WARNING_DAYS,
        "urgent_days": URGENT_DAYS,
        "providers": [_wallet(rows, name, report, why) for name in service.PROVIDER_IDS],
    }


def history(actor, provider: str) -> dict:
    """The wallet's entries, newest first."""
    _require(actor, COSTS)
    rows = AiWalletEntry.objects.for_user(actor, COSTS).filter(provider=_prepaid(provider))
    found = list(rows.select_related("expense", "created_by").order_by("-version")[: HISTORY + 1])
    undone = _taken_back(found[:HISTORY])
    return {"results": [_entry_data(entry, undone) for entry in found[:HISTORY]], "more": len(found) > HISTORY}


# --- the alert ------------------------------------------------------------------------------------------------------


def _lock(provider: str) -> None:
    # guard: unscoped-ok: an advisory lock, no rows read
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_advisory_xact_lock(%s)", [_LOCK_BASE + PREPAID.index(provider)])


def _text(name: str, level: str, remaining: int) -> str:
    if remaining <= 0:
        return f"{NAMES[name]} has no credit left by our count. Top it up, or reconcile its balance."
    days = URGENT_DAYS if level == URGENT else WARNING_DAYS
    return f"{NAMES[name]} credit lasts less than {days} days at the spend of the last week. Top it up."


def _check(report: service.SpendReport) -> None:
    for name in PREPAID:
        spend = report.providers[name]
        with transaction.atomic():
            _lock(name)  # against a top-up being recorded, and another check
            # guard: unscoped-ok: system path; the wallet is compared here and shown to nobody
            entries = _entries(AiWalletEntry.objects.all(), name)
            remaining, _ = _remaining(entries, spend, report.unsplit_micro_usd)
            if remaining is None:
                continue  # nobody can say: nothing is opened, nothing is resolved
            level = _level(remaining, _days_left(remaining, *_window(spend, report.as_of)))
            if level == OK:
                alerts.resolve_alert(f"{LOW_KIND}:{name}")
                continue
            alerts.open_alert(
                LOW_KIND,
                Severity.CRITICAL if level == URGENT else Severity.WARNING,
                subject_type=Subject.PANEL,
                text=_text(name, level, remaining),
                dedupe=f"{LOW_KIND}:{name}",
                audience=OWNERS,
                link=SCREEN,
            )


def check_quietly(report: service.SpendReport | None = None) -> str | None:
    """Checks the wallets against the service's report (read now unless given). It never raises: whoever calls it has
    other work to do. Returns the fixed code of what went wrong, or None."""
    try:
        _check(report or _read())
    except service.ServiceError as exc:
        # guard: not-a-secret: compares the service client's fixed error code
        return None if exc.code == service.NOT_FOUND else exc.code
    except Exception as exc:  # the type only: an error's text may quote a value
        logger.error("ai wallet check failed: %s", type(exc).__name__)
        return "internal"
    return None


# --- writes ---------------------------------------------------------------------------------------------------------


def _require_topup(permissions) -> None:
    """Money spent is an expense, so whoever records a top-up may record expenses too."""
    if MANAGE not in permissions or EXPENSES_MANAGE not in permissions:
        raise Forbidden("You do not have permission to do this.", "permission_denied")


# Checked by the view before it reads the request: a refused caller gets 403 (audited).
@audit.refusals("aireviewer.wallet_topped_up", target_type="ai_provider")
def may_top_up(actor, *, request=None) -> None:
    _require_topup(rbac.effective_permissions(actor))


@audit.refusals("aireviewer.wallet_reconciled", target_type="ai_provider")
def may_reconcile(actor, *, request=None) -> None:
    _require(actor, MANAGE)


def _prepaid(provider: str) -> str:
    if provider not in service.PROVIDER_IDS:
        raise NotFound("This provider does not exist.", "not_found")
    if provider not in PREPAID:
        raise Conflict("This provider is billed after use: it has no wallet.", "no_wallet")
    return provider


def _next_version(provider: str, version: int | None) -> int:
    """Under the wallet's lock: the same write sent twice names an old version the second time."""
    if version is None:
        raise VersionRequired("Name the version this change was made on.", "version_required")
    # guard: unscoped-ok: the wallet's newest version, under its lock; the caller holds aireviewer.manage
    newest = AiWalletEntry.objects.filter(provider=provider).order_by("-version").first()
    current = newest.version if newest else 0
    if version != current:
        raise StaleVersion(current)
    return current + 1


def _in_balance(provider: str, paid_on, said: bool | None) -> bool:
    """Whether the balance last typed held this top-up already."""
    # guard: unscoped-ok: the wallet's last reconcile, under its lock; the caller holds aireviewer.manage
    rows = AiWalletEntry.objects.filter(provider=provider, kind=Kind.RECONCILE)
    last = rows.order_by("-version").first()
    day = timezone.localdate(last.created_at) if last else None
    if day is None or paid_on > day:
        if said:
            raise Invalid("No balance was reconciled on or after that day.", "not_in_balance")
        return False
    if paid_on < day:
        return True
    if said is None:
        raise Invalid(
            "The balance was reconciled on that same day: say whether it held this top-up already.",
            "in_balance_required",
        )
    return said


def _credit(credit_micro: int | None, amount_minor: int, currency: str) -> int:
    if credit_micro is not None:
        return credit_micro
    if currency != "USD":
        raise Invalid("Say how many US dollars the provider credited.", "credit_required")
    return amount_minor * MICRO_PER_CENT  # a positive whole number (the view); the ledger bounds it


@audit.refusals("aireviewer.wallet_topped_up", target_type="ai_provider")
def top_up(
    actor,
    provider: str,
    *,
    version: int | None,
    paid_on,
    vendor,
    amount_minor: int,
    currency: str,
    credit_micro: int | None = None,
    category=None,
    fx_rate=None,
    fx_currency: str = "",
    paid_from: str = "",
    note: str = "",
    in_balance: bool | None = None,
    request=None,
) -> AiWalletEntry:
    """Money added at a provider: its expense, wholly under the Khatwa AI service, and the wallet's entry. The
    expense's rules, permission and step-up (``finance.expenses``) are the ledger's own."""
    _require_topup(rbac.effective_permissions(actor))
    provider = _prepaid(provider)
    credit = _credit(credit_micro, amount_minor, currency)
    with transaction.atomic(), audit.batch():
        actor, permissions = rbac.lock_actor(actor)
        _require_topup(permissions)
        _lock(provider)
        number = _next_version(provider, version)
        held = _in_balance(provider, paid_on, in_balance)
        expense = expenses.record_expense(
            actor,
            spent_on=paid_on,
            vendor=vendor,
            amount_minor=amount_minor,
            currency_code=currency,
            category=category,
            fx_rate=fx_rate,
            fx_currency=fx_currency,
            paid_from_label=paid_from,
            note=note,
            allocations=[{"service": Service.KHATWA_AI, "amount_minor": amount_minor}],
            request=request,
        )
        entry = AiWalletEntry.objects.create(
            provider=provider,
            version=number,
            kind=Kind.TOPUP,
            credit_micro=credit,
            paid_on=paid_on,
            in_balance=held,
            expense=expense,
            created_by=actor,
        )
        audit.record(
            "aireviewer.wallet_topped_up",
            actor=actor,
            target_type="ai_provider",
            target_id=provider,
            request=request,
            details={"provider": provider, "wallet_version": number, "expense_id": str(expense.pk)},
        )
    return entry


@audit.refusals("aireviewer.wallet_reconciled", target_type="ai_provider")
def reconcile(actor, provider: str, *, balance_micro: int, version: int | None, request=None) -> AiWalletEntry:
    """The balance the provider's page shows, kept with the service's lifetime total of this very moment. Refused when
    the service does not answer: an older total would count some calls twice."""
    _require(actor, MANAGE)
    _require_enabled()
    provider = _prepaid(provider)
    try:
        report = _read()
    except service.ServiceError as exc:
        raise _failed(exc) from None
    spend = report.providers[provider]
    with transaction.atomic(), audit.batch():
        actor, permissions = rbac.lock_actor(actor)
        if MANAGE not in permissions:
            _require(actor, MANAGE)
        _lock(provider)
        number = _next_version(provider, version)
        rbac.require_session(actor, request)
        accounts.require_step_up(getattr(request, "staff_session", None), TENANT_PURPOSE)
        entries = _entries(AiWalletEntry.objects.for_user(actor, MANAGE), provider)
        expected, _ = _remaining(entries, spend, report.unsplit_micro_usd)
        entry = AiWalletEntry.objects.create(
            provider=provider,
            version=number,
            kind=Kind.RECONCILE,
            balance_micro=balance_micro,
            expected_micro=expected,
            total_micro=spend.total_micro_usd,
            created_by=actor,
        )
        audit.record(
            "aireviewer.wallet_reconciled",
            actor=actor,
            target_type="ai_provider",
            target_id=provider,
            request=request,
            details={"provider": provider, "wallet_version": number, "differs": expected != balance_micro},
        )
    return entry


def entry_data(entry: AiWalletEntry) -> dict:
    return _entry_data(entry, set())
