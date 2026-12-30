"""Expenses and their reversals. Every write needs ``finance.expenses.manage`` and a fresh step-up
(``finance.expenses``), and is audited with ids, the month and flags, **never an amount, a label or free text**.

- **record**: an active vendor and category (the vendor's default category when none is named), a day up to today
  (Cairo), an amount in integer minor units with its currency, optionally the day's exchange rate as a pair, and
  optionally the allocation: lines naming a client and/or a service, which add up exactly to the amount.
- **reverse**: a ``reversal`` row names the expense, with a reason, and copies it, its day and its lines. A row is
  reversed at most once (409 ``already_reversed``) and a reversal is never reversed. Nothing is edited or deleted.
- Each row takes the next ``number`` of one gapless series, a reversal its own.

Lock order (DEVELOPMENT.md): the actor, the vendor (a new expense) or the reversed expense, then the session, the
step-up, the number's counter, the write, the vendor's reminders it clears (``reminders``) and the audit events.
"""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal

from django.db import IntegrityError, transaction
from django.utils import timezone

from audit import services as audit
from core.currencies import require_listed
from core.periods import EARLIEST
from finance.services import cairo_today
from fleet.models import Client
from rbac import services as rbac

from . import reminders
from .exceptions import Conflict, Invalid, NotFound
from .models import FX_DIGITS, FX_PLACES, NOTE_MAX, Expense, ExpenseAllocation, ExpenseCounter, Service, Vendor
from .services import active_category, currency, paid_from, require_manage, step_up, text

MAX_MINOR = 10**13  # an amount's upper bound in minor units, as finance's (design/finance.md §2.2)
MAX_LINES = 50
_DECIMAL = re.compile(rf"^\d{{1,{FX_DIGITS - FX_PLACES}}}(\.\d{{1,{FX_PLACES}}})?$", re.ASCII)


@audit.refusals("finance.expense_recorded", target_type="expense")
def may_record(actor, *, request=None) -> None:
    require_manage(rbac.effective_permissions(actor))


@audit.refusals("finance.expense_reversed", target_type="expense")
def may_reverse(actor, *, request=None) -> None:
    require_manage(rbac.effective_permissions(actor))


def whole(value) -> int:
    if type(value) is not int or not 0 < value <= MAX_MINOR:
        raise Invalid("Give the amount as a whole number of minor units, above zero.", "invalid_amount")
    return value


def _billed_in(vendor: Vendor, code: str) -> str | None:
    """``code`` if this vendor has a bill in it: hidden means not offered for new vendors, not that a real bill of an
    old one is refused (owner, 30 Dec)."""
    # guard: unscoped-ok: one fact about the locked vendor, for the currencies list's exception
    return code if Expense.objects.filter(vendor=vendor, currency=code).exists() else None


def _fx(rate, to_currency, from_currency: str) -> dict:
    if rate in (None, "") and not to_currency:
        return {"fx_rate": None, "fx_currency": ""}
    if rate in (None, "") or not to_currency:
        raise Invalid("Give the exchange rate and its currency together, or neither.", "incomplete_fx")
    if not isinstance(rate, str) or not _DECIMAL.match(rate) or Decimal(rate) <= 0:
        raise Invalid("Give the exchange rate as a decimal string above zero.", "invalid_fx_rate")
    if currency(to_currency) == from_currency:
        raise Invalid("An exchange rate is between two currencies.", "same_currency")
    return {"fx_rate": Decimal(rate), "fx_currency": to_currency}


def _cycle(recurring, cycle) -> str:
    if not recurring:
        if cycle:
            raise Invalid("A cycle goes with a recurring expense.", "cycle_without_recurring")
        return ""
    if cycle not in Expense.Cycle.values:
        raise Invalid("Say how often it recurs: monthly or yearly.", "invalid_cycle")
    return cycle


def _lines(allocations, amount: int) -> list[dict]:
    if not allocations:
        return []
    if len(allocations) > MAX_LINES:
        raise Invalid(f"At most {MAX_LINES} allocation lines.", "too_many_lines")
    lines, seen = [], set()
    for entry in allocations:
        client, service = entry.get("client"), entry.get("service") or ""
        if service and service not in Service.values:
            raise Invalid("Choose a known service.", "invalid_service")
        if client is None and not service:
            raise Invalid("A line names a client, a service or both.", "empty_line")
        if (client, service) in seen:
            raise Invalid("One line for each client and service.", "repeated_line")
        seen.add((client, service))
        lines.append({"client_id": client, "service": service, "amount_minor": whole(entry.get("amount_minor"))})
    if sum(line["amount_minor"] for line in lines) != amount:
        raise Invalid("The allocation lines must add up to the amount.", "allocation_sum")
    wanted = {line["client_id"] for line in lines if line["client_id"] is not None}
    # guard: unscoped-ok: whether the clients named exist; the caller holds finance.expenses.manage (scope all)
    if wanted and Client.objects.filter(pk__in=wanted).count() != len(wanted):
        raise Invalid("A client named in the allocation does not exist.", "unknown_client")
    return lines


def _next_number() -> str:
    """The next number of the ledger, e.g. ``EXP-0043``. The counter stays locked until the caller's transaction ends:
    a rolled-back write gives its number back, and rows are numbered in the order they are recorded."""
    ExpenseCounter.objects.get_or_create(pk=1)  # guard: unscoped-ok: system counter
    # guard: unscoped-ok: the counter, locked in the recording transaction
    counter = ExpenseCounter.objects.select_for_update().get(pk=1)
    counter.last += 1
    counter.save(update_fields=["last"])
    return f"EXP-{counter.last:04d}"


def _audit_details(row: Expense) -> dict:
    return {
        "expense_id": str(row.pk),
        "vendor_id": str(row.vendor_id),
        "category_id": str(row.category_id),
        "month": f"{row.spent_on:%Y-%m}",
        "recurring": bool(row.cycle),
        "lines": row.allocation_count,
    }


@audit.refusals("finance.expense_recorded", target_type="expense")
def record(
    actor,
    *,
    spent_on,
    vendor,
    amount_minor,
    currency_code: str,
    category=None,
    fx_rate=None,
    fx_currency: str = "",
    paid_from_label: str = "",
    recurring: bool = False,
    cycle: str = "",
    note: str = "",
    allocations=None,
    request=None,
) -> Expense:
    if not isinstance(spent_on, date) or spent_on < EARLIEST:
        raise Invalid("Give the day the money was spent.", "invalid_date")
    if spent_on > cairo_today():
        raise Invalid("The day spent cannot be in the future (Cairo).", "spent_in_future")
    amount = whole(amount_minor)
    values = {
        "spent_on": spent_on,
        "amount_minor": amount,
        "currency": currency(currency_code),
        "paid_from": paid_from(paid_from_label),
        "cycle": _cycle(recurring, cycle or ""),
        "note": text(note, NOTE_MAX),
    }
    values.update(_fx(fx_rate, fx_currency, values["currency"]))
    with transaction.atomic(), audit.batch():
        actor, permissions = rbac.lock_actor(actor)
        require_manage(permissions)
        # guard: unscoped-ok: the vendor named, locked; the caller holds finance.expenses.manage (scope all)
        supplier = Vendor.objects.select_for_update(no_key=True).filter(pk=vendor).first()
        if supplier is None:
            raise Invalid("This vendor does not exist.", "unknown_vendor")
        if not supplier.active:
            raise Invalid("This vendor is switched off.", "inactive_vendor")
        chosen = category or supplier.category_id
        if chosen is None:
            raise Invalid("Choose a category.", "category_required")
        group = active_category(chosen)
        lines = _lines(allocations, amount)
        require_listed(values["currency"], "currency", kept=_billed_in(supplier, values["currency"]))
        require_listed(values["fx_currency"], "fx_currency")
        step_up(actor, request)
        # guard: unscoped-ok: system write under the vendor lock
        row = Expense.objects.create(
            number=_next_number(),
            kind=Expense.Kind.EXPENSE,
            vendor=supplier,
            category=group,
            allocation_count=len(lines),
            recorded_by=actor,
            recorded_at=timezone.now(),
            **values,
        )
        for line in lines:
            # guard: unscoped-ok: the new expense's own lines, in its transaction
            ExpenseAllocation.objects.create(expense=row, **line)
        reminders.expense_recorded(supplier)
        audit.record(
            "finance.expense_recorded",
            actor=actor,
            target_type="expense",
            target_id=row.pk,
            request=request,
            details=_audit_details(row),
        )
    return row


@audit.refusals("finance.expense_reversed", target_type="expense")
def reverse(actor, expense_id, *, reason: str, request=None) -> Expense:
    reason = text(reason, NOTE_MAX)
    if not reason:
        raise Invalid("Give the reason for the reversal.", "reason_required")
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        require_manage(permissions)
        # guard: unscoped-ok: the expense named, locked: a second reversal waits here, then sees the first
        original = Expense.objects.select_for_update(no_key=True).filter(pk=expense_id).first()
        if original is None:
            raise NotFound("This expense does not exist.", "not_found")
        if original.kind == Expense.Kind.REVERSAL:
            raise Conflict("A reversal cannot be reversed: record the expense again.", "cannot_reverse_reversal")
        # guard: unscoped-ok: whether the locked expense was reversed already
        if Expense.objects.filter(reverses=original).exists():
            raise Conflict("This expense has already been reversed.", "already_reversed")
        step_up(actor, request)
        copied = (
            "spent_on",
            "vendor_id",
            "category_id",
            "amount_minor",
            "currency",
            "fx_rate",
            "fx_currency",
            "paid_from",
            "cycle",
            "allocation_count",
        )
        try:
            with transaction.atomic():
                # guard: unscoped-ok: system write under the expense lock
                row = Expense.objects.create(
                    number=_next_number(),
                    kind=Expense.Kind.REVERSAL,
                    reverses=original,
                    reason=reason,
                    recorded_by=actor,
                    recorded_at=timezone.now(),
                    **{name: getattr(original, name) for name in copied},
                )
                # guard: unscoped-ok: the locked expense's own lines, copied to its reversal
                for line in ExpenseAllocation.objects.filter(expense=original):
                    # guard: unscoped-ok: the reversal's own lines, in its transaction
                    ExpenseAllocation.objects.create(
                        expense=row, client_id=line.client_id, service=line.service, amount_minor=line.amount_minor
                    )
        except IntegrityError:
            raise Conflict("This expense has already been reversed.", "already_reversed") from None
        audit.record(
            "finance.expense_reversed",
            actor=actor,
            target_type="expense",
            target_id=original.pk,
            request=request,
            details={**_audit_details(row), "reversed_expense_id": str(original.pk), "reason_given": True},
        )
    return row
