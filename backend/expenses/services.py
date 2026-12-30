"""Writes to the vendor register and the expense categories.

Every write needs ``finance.expenses.manage`` and a **fresh step-up** (purpose ``finance.expenses``, single use, spent
only on a write that would happen), and is audited with ids and field names, **never a name, a label or a note**.
A change names the version it was made from (428 ``version_required``, 409 ``stale_version``). Nothing is deleted.

Lock order (DEVELOPMENT.md, "Lock order"): the actor (step 1), the row, then the session (step 3), the step-up, the
write and the audit event (last).
"""

from __future__ import annotations

import re

from django.db import IntegrityError, transaction
from django.db.models import Q

from accounts import services as accounts
from accounts.models import StaffUser
from audit import services as audit
from core.currencies import require_listed
from core.periods import parse_period
from rbac import services as rbac

from .exceptions import Conflict, Forbidden, Invalid, NotFound, StaleVersion, VersionRequired
from .models import (
    CURRENCY,
    LABEL_MAX,
    MANAGE,
    NAME_MAX,
    NOTE_MAX,
    PURPOSE_MAX,
    Billing,
    Expense,
    ExpenseCategory,
    Service,
    Vendor,
)

PURPOSE = "finance.expenses"  # the step-up purpose (accounts.services.STEP_UP_PURPOSES)
# 6 digits or more in a label could be part of a card or account number
LABEL_DIGITS = 6


def require_manage(permissions: dict) -> None:
    if MANAGE not in permissions:
        raise Forbidden(f"You need the {MANAGE} permission.", "permission_denied")


def step_up(actor, request, purpose: str = PURPOSE) -> None:
    rbac.require_session(actor, request)
    accounts.require_step_up(getattr(request, "staff_session", None), purpose)


# Checked by the view before it reads the request or looks anything up: a refused caller gets 403 (audited), never a
# 400 or a 404. The service checks again under its locks.
@audit.refusals("finance.vendor_saved", target_type="vendor")
def may_save_vendor(actor, *, request=None) -> None:
    require_manage(rbac.effective_permissions(actor))


@audit.refusals("finance.expense_category_saved", target_type="expense_category")
def may_save_category(actor, *, request=None) -> None:
    require_manage(rbac.effective_permissions(actor))


def text(value, limit: int) -> str:
    cleaned = (value or "").strip()
    if len(cleaned) > limit:
        raise Invalid(f"At most {limit} characters.", "too_long")
    return cleaned


def without_number(cleaned: str, message: str) -> str:
    """Refuses a text with 6 or more digits in it, whatever separates them."""
    if sum(char.isdigit() for char in cleaned) >= LABEL_DIGITS:
        raise Invalid(message, "label_has_number")
    return cleaned


def paid_from(value) -> str:
    """A card or account LABEL, never its number."""
    return without_number(text(value, LABEL_MAX), "Give a name for the card or account, never its number.")


def currency(value: str) -> str:
    if not isinstance(value, str) or not re.fullmatch(CURRENCY, value):
        raise Invalid("Give an ISO 4217 currency code.", "invalid_currency")
    return value


def filter_expenses(
    rows, *, period=None, vendor=None, category=None, client=None, service="", recurring=None, paid_from=""
):
    """``rows`` (an ``Expense`` queryset the caller scoped) narrowed as the expenses page asks. The page, its report
    and its export (``exports``) all use this, so they always hold the same rows. ``period``: a
    ``core.periods.Period``. ``client`` and ``service`` choose whole expenses. ``paid_from``: the exact label."""
    if period is not None:
        if period.first is not None:
            rows = rows.filter(spent_on__gte=period.first)
        rows = rows.filter(spent_on__lte=period.last)
    if vendor is not None:
        rows = rows.filter(vendor_id=vendor)
    if category is not None:
        rows = rows.filter(category_id=category)
    line = {}
    if client is not None:
        line["allocations__client_id"] = client
    if service:
        line["allocations__service"] = service
    if line:
        rows = rows.filter(**line)  # one filter: client and service on the same line
    if recurring is not None:
        rows = rows.exclude(cycle="") if recurring else rows.filter(cycle="")
    if paid_from:
        rows = rows.filter(paid_from=paid_from)
    return rows.distinct()


def name(value) -> str:
    cleaned = text(value, NAME_MAX)
    if not cleaned:
        raise Invalid("Give a name.", "name_required")
    return cleaned


def _clean_category_fields(values: dict) -> dict:
    cleaned = {}
    if "name" in values:
        cleaned["name"] = name(values["name"])
    if "name_ar" in values:
        cleaned["name_ar"] = text(values["name_ar"], NAME_MAX)
    if "active" in values:
        cleaned["active"] = bool(values["active"])
    return cleaned


def active_category(pk) -> ExpenseCategory:
    # guard: unscoped-ok: the category the caller named, read by a holder of finance.expenses.manage (scope all)
    category = ExpenseCategory.objects.filter(pk=pk).first()
    if category is None:
        raise Invalid("This category does not exist.", "unknown_category")
    if not category.active:
        raise Invalid("This category is switched off.", "inactive_category")
    return category


def possible_owners():
    """The staff a vendor can be given to: active accounts whose invitation was taken up."""
    # guard: unscoped-ok: staff ids and names, for holders of finance.expenses.manage (scope all) only
    return StaffUser.objects.filter(is_active=True, activated_at__isnull=False)


def _billing_fields(values: dict, current: Vendor | None) -> dict:
    """``billing`` with its due date, checked together. A due field the new billing has no place for is cleared when
    the request does not name it, and refused when it does."""
    if not {"billing", "due_day", "due_month"} & set(values):
        return {}
    billing = (values["billing"] or "") if "billing" in values else (current.billing if current else "")
    if billing and billing not in Billing.values:
        raise Invalid("Choose how the vendor bills.", "invalid_billing")
    cleaned = {"billing": billing}
    for field, used, last in (
        ("due_day", billing not in ("", Billing.PREPAID), 31),
        ("due_month", billing == Billing.YEARLY, 12),
    ):
        value = values[field] if field in values else getattr(current, field, None) if used else None
        if value is not None and not used:
            raise Invalid("This way of billing has no such due date.", f"{field}_not_used")
        if value is not None and not 1 <= value <= last:
            raise Invalid(f"From 1 to {last}.", f"invalid_{field}")
        cleaned[field] = value
    if billing == Billing.YEARLY and (cleaned["due_day"] is None) != (cleaned["due_month"] is None):
        raise Invalid("Give the day and the month it renews, or neither.", "incomplete_due_date")
    return cleaned


def billed_in(vendor: Vendor, code: str) -> str | None:
    """``code`` if it is this vendor's own currency, or one of its bills was in it or billed in it and paid in another:
    hidden means not offered for new vendors, not that a real bill of an old one is refused (owner, 30 Dec)."""
    # guard: not-a-secret: an ISO currency code
    if code and code == vendor.currency:
        return code
    # guard: unscoped-ok: one fact about the locked vendor, for the currencies list's exception
    return code if Expense.objects.filter(Q(currency=code) | Q(fx_currency=code), vendor=vendor).exists() else None


def _clean_vendor_fields(values: dict, current: Vendor | None) -> dict:
    cleaned = {}
    if "name" in values:
        cleaned["name"] = name(values["name"])
    if "purpose" in values:
        cleaned["purpose"] = text(values["purpose"], PURPOSE_MAX)
    if "category" in values:
        pk = values["category"]
        # a vendor may keep a category that was switched off later; it cannot be moved to one
        if pk is None:
            cleaned["category"] = None
        elif current is None or current.category_id != pk:
            cleaned["category"] = active_category(pk)
    if "currency" in values:
        cleaned["currency"] = currency(values["currency"]) if values["currency"] else ""
        code = cleaned["currency"]
        require_listed(code, "currency", kept=billed_in(current, code) if current is not None else None)
    if "paid_from" in values:
        cleaned["paid_from"] = paid_from(values["paid_from"])
    if "service" in values:
        service = values["service"] or ""
        if service and service not in Service.values:
            raise Invalid("Choose a known service.", "invalid_service")
        cleaned["service"] = service
    cleaned.update(_billing_fields(values, current))
    if "owner" in values:
        pk = values["owner"]
        # a vendor may keep an owner who was deactivated later; it cannot be given to one
        if pk is None:
            cleaned["owner"] = None
        elif current is None or current.owner_id != pk:
            cleaned["owner"] = possible_owners().filter(pk=pk).first()
            if cleaned["owner"] is None:
                raise Invalid("Choose an active staff member.", "invalid_owner")
    if "note" in values:
        cleaned["note"] = text(values["note"], NOTE_MAX)
    if "active" in values:
        cleaned["active"] = bool(values["active"])
    return cleaned


def save_named(row, fields: list[str] | None) -> None:
    """Saves ``row``; a name already taken is a 409."""
    try:
        with transaction.atomic():
            row.save(update_fields=fields)
    except IntegrityError:
        raise Conflict("This name is already used.", "name_taken") from None


def _audit(target_type: str, row, actor, request, *, created: bool, fields: list[str]) -> None:
    details = {f"{target_type}_id": str(row.pk), "created": created, "fields": sorted(fields)}
    event = {"actor": actor, "target_type": target_type, "target_id": row.pk, "request": request, "details": details}
    # one literal action each: the call-site scan (tests/audit) reads them
    if target_type == "vendor":
        audit.record("finance.vendor_saved", **event)
    else:
        audit.record("finance.expense_category_saved", **event)


def _create(model, target_type, actor, values: dict, clean, request, **extra):
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        require_manage(permissions)
        cleaned = clean(values)
        if "name" not in cleaned:
            raise Invalid("Give a name.", "name_required")
        step_up(actor, request)
        row = model(**cleaned, **dict.fromkeys(extra.get("actor_fields", ()), actor))
        save_named(row, None)
        _audit(target_type, row, actor, request, created=True, fields=list(cleaned))
    return row


def _update(model, target_type, actor, pk, values: dict, version, clean, request):
    if version is None:
        raise VersionRequired("Send the version you changed.", "version_required")
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        require_manage(permissions)
        # guard: unscoped-ok: the row the caller named, locked; the caller holds finance.expenses.manage (scope all)
        row = model.objects.select_for_update(no_key=True).filter(pk=pk).first()
        if row is None:
            raise NotFound("This record does not exist.", "not_found")
        if row.version != version:
            raise StaleVersion()
        cleaned = clean(values, row)
        changed = [name for name, value in cleaned.items() if getattr(row, name) != value]
        if not changed:
            return row  # nothing to write: no step-up spent, nothing audited
        step_up(actor, request)
        for name in changed:
            setattr(row, name, cleaned[name])
        row.version += 1
        save_named(row, [*changed, "version", "updated_at"])
        _audit(target_type, row, actor, request, created=False, fields=changed)
    return row


@audit.refusals("finance.expense_category_saved", target_type="expense_category")
def create_category(actor, values: dict, *, request=None) -> ExpenseCategory:
    return _create(
        ExpenseCategory,
        "expense_category",
        actor,
        values,
        _clean_category_fields,
        request,
    )


@audit.refusals("finance.expense_category_saved", target_type="expense_category")
def update_category(actor, pk, values: dict, *, version, request=None) -> ExpenseCategory:
    return _update(
        ExpenseCategory,
        "expense_category",
        actor,
        pk,
        values,
        version,
        lambda data, _row: _clean_category_fields(data),
        request,
    )


@audit.refusals("finance.vendor_saved", target_type="vendor")
def create_vendor(actor, values: dict, *, request=None) -> Vendor:
    return _create(
        Vendor,
        "vendor",
        actor,
        values,
        lambda data: _clean_vendor_fields(data, None),
        request,
        actor_fields=("created_by",),
    )


@audit.refusals("finance.vendor_saved", target_type="vendor")
def update_vendor(actor, pk, values: dict, *, version, request=None) -> Vendor:
    return _update(Vendor, "vendor", actor, pk, values, version, _clean_vendor_fields, request)


def record_expense(actor, **expense) -> Expense:
    """A new expense for another app's money that is one (a provider's top-up), by the ledger's own rules, permission
    and step-up; see ``ledger.record``."""
    from . import ledger  # here: the ledger is built on this module

    return ledger.record(actor, **expense)


# --- for the Reports section (docs/design/reports.md) ----------------------------------------------------------------
# They read finance, which nothing else in this module does, so they are imported when called.


def may_read_profit_and_loss(user) -> str:
    """The key the reader reads expenses with, or ``Forbidden``, as on the profit and loss page."""
    from . import profit_loss

    return profit_loss.may_read(user)


def profit_in_egp(user, key: str, period) -> dict:
    """The profit and loss of ``period``; ``key``: what ``may_read_profit_and_loss`` gave."""
    from . import profit_loss

    return profit_loss.report(user, key, period)


def categories_in_egp(user, key: str, period) -> list[dict]:
    """What each category cost in ``period``, the largest first, over all its currencies."""
    from . import reports

    return reports.report(user, key, period)["by_category_converted"]


def client_costs_in_egp(user, key: str, first, last) -> dict:
    """What the ledger allocates to each client in the days given."""
    from . import reports

    return reports.client_costs(user, key, first, last)


def profit_and_loss(user, query: dict) -> dict:
    """The profit and loss page's answer to ``query`` (``period``, ``from``, ``to``), for the exports: refused as the
    page refuses, with the page's own default period."""
    from . import profit_loss  # here: it reads finance, which nothing else in this module does

    key = profit_loss.may_read(user)
    period = parse_period(query, profit_loss.cairo_today()) or profit_loss.default_period()
    return profit_loss.report(user, key, period)
