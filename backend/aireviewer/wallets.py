"""The wallets of the prepaid providers (owner, 25 Dec): what is left at each and how many days it lasts.

**Remaining** = the balance last reconciled + the top-ups counted since - what the service charged since. "Since" is
no time: a reconcile keeps the service's lifetime total for the provider, read in the same request, and the difference
of two totals is the spend. So a call at the very moment of a reconcile is counted once. Before the first reconcile it
is all top-ups - the lifetime total.

It is null, with a ``reason``, when it cannot be said: no entry yet (``not_set_up``); more spent than was ever topped
up, or spend that names no provider, and never reconciled (``reconcile_first``); a lifetime total that was seen to go
down, so the service's ledger is another (``reconcile_again``: a ``reset`` entry keeps it so until somebody reconciles,
even when the total has grown past the old one again); a service without this report (``not_reported``) or one
that never answered, or not for this provider (``unavailable``).

**A top-up** is one expense under the Khatwa AI service and one entry, in one transaction. One dated before the last
reconcile's day is in that balance already; on the same day the person says whether it is. Reversing the expense takes
it back.

**Days left** = remaining / the average of today and the six days before it, over the time really gone (from the
provider's first day of spend if that is later, a day at least). With no spend there is no such number.

**Readings.** One is used for FRESH_SECONDS, so that a page view does not ask the service each time; a reconcile and
the hourly check always ask. When the service does not answer, the last good reading is shown with its time
(``stale``), all figures as of then: it moves no alert. A reading older than the last reconcile, or than one already
kept (a slow answer), is never used.

**The alert** (``aireviewer.wallet_low``, Owners only, no amounts): one per provider. A warning below WARNING_DAYS, it
becomes critical below URGENT_DAYS or with nothing left. The average moves with the hours of a day, so it is resolved
only from RESOLVE_DAYS on, without any spend, or when a top-up or reconcile made after it brought more than
WARNING_DAYS; one that brought less than that turns a critical alert into a new warning. ``aireviewer.wallet_reconcile``
warns while only a reconcile can say what is left, because the first alert is blind until then. Checked after
each read and by the hourly ``aireviewer_usage_snapshot``, both in ``web`` (decision 52).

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
from notifications.models import OWNERS, Alert, Severity, Subject
from rbac import services as rbac

from . import client as service
from . import free_tier
from .exceptions import Conflict, Forbidden, Invalid, NotFound, StaleVersion, VersionRequired
from .models import COSTS, MANAGE, PREPAID, AiWalletEntry
from .providers import NAMES, SCREEN
from .services import TENANT_PURPOSE, _failed, _require, _require_enabled

logger = logging.getLogger(__name__)

LOW_KIND = "aireviewer.wallet_low"
RECONCILE_KIND = "aireviewer.wallet_reconcile"
WARNING_DAYS, URGENT_DAYS = 7, 3
RESOLVE_DAYS = 10
WINDOW_DAYS = 7
DAY_SECONDS = 24 * 60 * 60
MICRO_PER_CENT = 10_000
HISTORY = 100
_LOCK_BASE = 734_520  # pg advisory locks: base + the provider's place in PREPAID
MAX_MICRO = 10**12  # a million US dollars: a typing guard
_LAST_READING = "aireviewer.provider_spend.v2"  # (the report, when it was asked for)
_FAILED = "aireviewer.provider_spend_failed.v2"  # why the last request failed
_HIGHEST = "aireviewer.provider_total.v2:"  # + provider: the highest lifetime total seen, and when
_KEEP_SECONDS = 30 * DAY_SECONDS
FRESH_SECONDS = 60

NOT_SET_UP, RECONCILE_FIRST, RECONCILE_AGAIN = "not_set_up", "reconcile_first", "reconcile_again"
NOT_REPORTED, UNAVAILABLE = "not_reported", "unavailable"
OK, LOW, URGENT = "ok", "low", "urgent"
NO_SPEND = "no_spend"
Kind = AiWalletEntry.Kind


# --- the service's reading ------------------------------------------------------------------------------------------


def _read() -> service.SpendReport:
    """The service's report now. It becomes the last reading unless a newer one was kept meanwhile."""
    today = timezone.localdate()
    first = min(month_of(today), today - timedelta(days=WINDOW_DAYS - 1))
    report = service.provider_spend(first, today)
    kept = cache.get(_LAST_READING)
    if kept is None or kept[0].as_of <= report.as_of:
        cache.set(_LAST_READING, (report, timezone.now()), _KEEP_SECONDS)
    cache.delete(_FAILED)
    return report


def _reading() -> tuple[service.SpendReport | None, str | None]:
    """The report, at most FRESH_SECONDS old, or the last good one with the reason it is not new; ``(None, reason)``
    when there is none. A failed request is not repeated within the same time: each reader would wait for it."""
    kept = cache.get(_LAST_READING)
    if kept is not None and timezone.now() - kept[1] < timedelta(seconds=FRESH_SECONDS):
        return kept[0], None
    reason = cache.get(_FAILED)
    if reason is None:
        try:
            _read()
            return cache.get(_LAST_READING)[0], None  # a newer one, if this answer was slow
        except service.ServiceError as exc:
            # guard: not-a-secret: compares the service client's fixed error code
            reason = NOT_REPORTED if exc.code == service.NOT_FOUND else UNAVAILABLE
            cache.set(_FAILED, reason, FRESH_SECONDS)
    return (kept[0] if kept else None), reason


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


def _remaining(entries, name: str, report: service.SpendReport) -> tuple[int | None, str | None]:
    spend = report.providers.get(name)
    if spend is None:
        return None, UNAVAILABLE if entries else NOT_SET_UP
    undone = _taken_back(entries)
    if all(entry.kind == Kind.RESET or entry.pk in undone for entry in entries):
        return None, NOT_SET_UP  # nothing was ever put in, or all of it was taken back
    if any(entry.kind == Kind.RESET for entry in entries):
        return None, RECONCILE_AGAIN
    added = sum(e.credit_micro for e in entries if e.kind == Kind.TOPUP and not e.in_balance and e.pk not in undone)
    base = entries[0] if entries and entries[0].kind == Kind.RECONCILE else None
    if base is not None:
        if report.as_of < base.read_at:
            return None, UNAVAILABLE  # a slow answer, from before the balance was typed
        if spend.total_micro_usd < base.total_micro:
            return None, RECONCILE_AGAIN
        return base.balance_micro + added - (spend.total_micro_usd - base.total_micro), None
    if not added:
        return None, NOT_SET_UP
    if report.unsplit_micro_usd or spend.total_micro_usd > added:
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
        "recorded_by": str(entry.created_by_id) if entry.created_by_id else None,
        "recorded_by_name": entry.created_by.name if entry.created_by_id else None,
    }
    if entry.kind == Kind.RESET:
        return data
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
    spend = report.providers.get(name) if report else None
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
    remaining, reason = _remaining(entries, name, report) if report else (None, why if entries else NOT_SET_UP)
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
    tier = free_tier.latest(ask=why != UNAVAILABLE)
    return {
        "enabled": True,
        "as_of": report.as_of if report else None,
        "stale": why is not None,
        "stale_reason": why,
        "warning_days": WARNING_DAYS,
        "urgent_days": URGENT_DAYS,
        "providers": [
            {**_wallet(rows, name, report, why), "azure_tier": tier if name == free_tier.AZURE else None}
            for name in service.PROVIDER_IDS
            if name not in service.OPTIONAL_IDS or (report and name in report.providers) or rows.filter(provider=name)
        ],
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
    # what happened, not what is: the text is kept while the days left go up and down
    return f"{NAMES[name]} credit fell below {days} days at the spend of the week before. Top it up."


def _note_reset(name: str, entries: list, report: service.SpendReport) -> None:
    """Keeps, once until the next reconcile, that the lifetime total went down: below the one of the last reconcile,
    or below the highest seen since (in the cache, so best effort). Only readings taken after those count."""
    spend = report.providers[name]
    base = entries[0] if entries and entries[0].kind == Kind.RECONCILE else None
    seen = [(base.total_micro, base.read_at)] if base else []
    highest = cache.get(_HIGHEST + name)
    if highest is not None and (base is None or highest[1] >= base.read_at):
        seen.append(highest)
    fell = any(at <= report.as_of and spend.total_micro_usd < total for total, at in seen)
    if fell and entries and all(entry.kind != Kind.RESET for entry in entries):
        entry = AiWalletEntry.objects.create(  # guard: unscoped-ok: system write, under the wallet's lock
            provider=name,
            version=entries[-1].version + 1,
            kind=Kind.RESET,
            total_micro=spend.total_micro_usd,
            read_at=report.as_of,
        )
        entries.append(entry)
    if fell or highest is None or (highest[1] <= report.as_of and spend.total_micro_usd >= highest[0]):
        cache.set(_HIGHEST + name, (spend.total_micro_usd, report.as_of), _KEEP_SECONDS)


def _check(report: service.SpendReport) -> None:
    for name in PREPAID:
        spend = report.providers.get(name)
        if spend is None:
            continue
        with transaction.atomic(), audit.batch():
            _lock(name)  # against a top-up being recorded, and another check
            # guard: unscoped-ok: system path; the wallet is compared here and shown to nobody
            entries = _entries(AiWalletEntry.objects.all(), name)
            _note_reset(name, entries, report)
            remaining, reason = _remaining(entries, name, report)
            days = _days_left(remaining, *_window(spend, report.as_of)) if remaining is not None else None
            _alert(name, entries, remaining, days, reason)


def _alert(name: str, entries: list, remaining: int | None, days: int | None, reason: str | None) -> None:
    dedupe = f"{LOW_KIND}:{name}"
    if reason == NOT_SET_UP:  # the only top-up was taken back
        alerts.resolve_alert(dedupe)
    if reason in (RECONCILE_FIRST, RECONCILE_AGAIN):  # until then the low credit alert is blind
        alerts.open_alert(
            RECONCILE_KIND,
            Severity.WARNING,
            subject_type=Subject.PANEL,
            text=f"The panel cannot tell how much {NAMES[name]} credit is left. Reconcile its balance.",
            dedupe=f"{RECONCILE_KIND}:{name}",
            audience=OWNERS,
            link=SCREEN,
        )
    elif reason != UNAVAILABLE:
        alerts.resolve_alert(f"{RECONCILE_KIND}:{name}")
    if remaining is None:
        return  # nobody can say: nothing is opened, nothing else is resolved
    level = _level(remaining, days)
    # guard: unscoped-ok: system path; the wallet's own open alert
    alert = Alert.objects.filter(dedupe=dedupe, resolved_at__isnull=True).first()
    refilled = alert is not None and entries[-1].created_at > (alert.escalated_at or alert.opened_at)
    if level == OK:
        if refilled or days is None or days >= RESOLVE_DAYS:
            alerts.resolve_alert(dedupe)
        return
    if refilled and level == LOW and alert.severity == Severity.CRITICAL:
        alerts.resolve_alert(dedupe)  # its words are no longer true: a new warning follows
    alerts.open_alert(
        LOW_KIND,
        Severity.CRITICAL if level == URGENT else Severity.WARNING,
        subject_type=Subject.PANEL,
        text=_text(name, level, remaining),
        dedupe=dedupe,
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
    if credit_micro is None:
        if currency != "USD":
            raise Invalid("Say how many US dollars the provider credited.", "credit_required")
        credit_micro = amount_minor * MICRO_PER_CENT
    if credit_micro > MAX_MICRO:
        raise Invalid("At most a million US dollars at once.", "invalid_amount")
    return credit_micro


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
    spend = report.providers.get(provider)
    if spend is None:
        raise _failed(service.ServiceError(service.BAD_RESPONSE))
    with transaction.atomic(), audit.batch():
        actor, permissions = rbac.lock_actor(actor)
        if MANAGE not in permissions:
            _require(actor, MANAGE)
        _lock(provider)
        number = _next_version(provider, version)
        rbac.require_session(actor, request)
        accounts.require_step_up(getattr(request, "staff_session", None), TENANT_PURPOSE)
        entries = _entries(AiWalletEntry.objects.for_user(actor, MANAGE), provider)
        expected, _ = _remaining(entries, provider, report)
        entry = AiWalletEntry.objects.create(
            provider=provider,
            version=number,
            kind=Kind.RECONCILE,
            balance_micro=balance_micro,
            expected_micro=expected,
            total_micro=spend.total_micro_usd,
            read_at=report.as_of,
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


def entry_data(actor, entry: AiWalletEntry) -> dict:
    """A new entry, for who made it. What the panel expected is a cost, so only for who may see those."""
    data = _entry_data(entry, set())
    if COSTS not in rbac.effective_permissions(actor):
        data = {**data, **{key: None for key in ("expected_micro", "difference_micro") if key in data}}
    return data
