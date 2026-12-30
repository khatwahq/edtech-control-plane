"""The panel's finance Settings (design/finance.md §11.2), PR F5a: one row, read by finance readers, changed by
``finance.manage`` with a fresh step-up (purpose ``finance.settings``), versioned (428 ``version_required``, 409
``stale_version``) and audited ``finance.settings_changed`` with the changed field **names** only: never a rate, a
minimum, a band or a currency value.

The default commission terms start empty (no number in code or a migration); the student count source starts empty
(FQ14 is open); the company name (the seller an emailed invoice names, PR F9) and the invoice footer (copied into an
invoice's snapshot at issue) start empty; the payment terms (14 days) and the overdue days before a suspension proposal
(30) are the owner's.

Lock order (DEVELOPMENT.md, "Lock order"): the actor (step 1), the Settings row, then the session (step 3), the
step-up, the write and the audit event (last).
"""

from __future__ import annotations

import re
import unicodedata

from django.db import IntegrityError, transaction

from accounts import services as accounts
from audit import services as audit
from core.currencies import require_listed
from rbac import services as rbac

from .exceptions import Forbidden, Invalid, StaleVersion, VersionRequired
from .models import (
    COMPANY_NAME_MAX,
    CURRENCY,
    INVOICE_FOOTER_MAX,
    MANAGE,
    MAX_DAYS_SETTING,
    CommissionTerms,
    FinanceSettings,
)
from .services import check_bands, check_model

BUSINESS = "clients.business_metrics"
PURPOSE = "finance.settings"  # the step-up purpose (accounts.services.STEP_UP_PURPOSES)
TERMS_COLUMNS = {
    "model": "commission_model",
    "rate_bp": "commission_rate_bp",
    "minimum_minor": "commission_minimum_minor",
    "bands": "commission_bands",
    "currency": "commission_currency",
}
DAY_FIELDS = ("payment_terms_days", "overdue_proposal_days")
CURRENCY_RE = re.compile(CURRENCY)
# the name goes into an email's subject and the footer under an invoice: one line, so no control character and no other
# line break, and none of the marks that reorder what follows. Joiners and plain direction marks are part of Arabic text
_CONTROL = re.compile("[\x00-\x1f\x7f-\x9f\u2028\u2029\u202a-\u202e\u2066-\u2069]")


def current() -> FinanceSettings:
    """The Settings row, made on first use with every default empty but the two day counts."""
    # guard: unscoped-ok: the single Settings row; callers check the reader's permission
    row = FinanceSettings.objects.filter(singleton=True).first()
    if row is not None:
        return row
    try:
        with transaction.atomic():
            return FinanceSettings.objects.create()  # guard: unscoped-ok: the single row, made once
    except IntegrityError:  # made meanwhile by another request
        return FinanceSettings.objects.get(singleton=True)  # guard: unscoped-ok: the single row


def default_terms(row: FinanceSettings) -> dict | None:
    if not row.commission_model:
        return None
    return {key: getattr(row, column) for key, column in TERMS_COLUMNS.items()}


def _require(permissions: dict) -> None:
    if MANAGE not in permissions:
        raise Forbidden(f"You need the {MANAGE} permission.", "permission_denied")


@audit.refusals("finance.settings_changed", target_type="finance_settings")
def may_change(actor, *, request=None) -> None:
    """Checked by the view before it reads the request: a refused caller gets 403 (audited), never a 400."""
    _require(rbac.effective_permissions(actor))


@audit.refusals("finance.settings_changed", target_type="finance_settings")
def refuse_terms(actor, *, request=None) -> None:
    """The default terms' numbers are read only with ``clients.business_metrics``: a writer without it may not change
    them (it would blank or overwrite what it cannot see). Always refuses; the view calls it for that writer."""
    raise Forbidden("Changing the default commission terms needs clients.business_metrics too.", "permission_denied")


def _checked_terms(terms) -> dict:
    """The default commission terms as stored, or every column empty for ``None`` (no default)."""
    if terms is None:
        return dict.fromkeys(TERMS_COLUMNS.values())
    model = terms.get("model")
    check_model(model)
    if model not in CommissionTerms.Model.values:
        raise Invalid("Choose a commission model.", "invalid_model")
    if model in (CommissionTerms.Model.PER_ORDER,):
        raise Invalid("A fixed amount per order is set on one contract, never by default.", "per_order_not_default")
    check_bands(model, terms.get("bands"))
    currency = terms.get("currency")
    if currency is not None and not (isinstance(currency, str) and CURRENCY_RE.fullmatch(currency)):
        raise Invalid("Give an ISO 4217 currency code.", "invalid_currency")
    return {column: terms.get(key) for key, column in TERMS_COLUMNS.items()}


_BLANK_LETTERS = "\u115f\u1160\u3164\uffa0"  # Hangul fillers: letters to Unicode, nothing to a reader


def _one_line(text, longest: int) -> bool:
    """One line of text with a letter or a digit that a reader can see, or nothing at all."""
    if not isinstance(text, str) or len(text.strip()) > longest or _CONTROL.search(text):
        return False
    return not text.strip() or any(
        unicodedata.category(char)[0] in "LN" and char not in _BLANK_LETTERS for char in text
    )


def _checked(changes: dict) -> dict:
    values = {}
    if "commission_terms" in changes:
        values.update(_checked_terms(changes["commission_terms"]))
    if "student_count_source" in changes:
        source = changes["student_count_source"]
        if source is not None and source not in FinanceSettings.CountSource.values:
            raise Invalid("Choose a known student count.", "invalid_count_source")
        values["student_count_source"] = source
    if "company_name" in changes:
        name = changes["company_name"]
        if not _one_line(name, COMPANY_NAME_MAX):
            raise Invalid(f"Give the company's name: one line, at most {COMPANY_NAME_MAX} characters.", "invalid_name")
        values["company_name"] = name.strip()
    if "invoice_footer" in changes:
        footer = changes["invoice_footer"]
        if not _one_line(footer, INVOICE_FOOTER_MAX):
            raise Invalid(
                f"Give the invoice footer as one line of text, at most {INVOICE_FOOTER_MAX} characters.",
                "invalid_footer",
            )
        values["invoice_footer"] = footer.strip()
    for name in DAY_FIELDS:
        if name in changes:
            days = changes[name]
            if type(days) is not int or not 1 <= days <= MAX_DAYS_SETTING:
                raise Invalid(f"Give a number of days from 1 to {MAX_DAYS_SETTING}.", "invalid_days")
            values[name] = days
    return values


@audit.refusals("finance.settings_changed", target_type="finance_settings")
def change(actor, *, changes: dict, version: int | None, request=None) -> FinanceSettings:
    """Changes the Settings fields given. A change that changes nothing spends no step-up and records nothing."""
    values = _checked(changes)
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions)
        if "commission_terms" in changes and BUSINESS not in permissions:
            # re-checked under the lock, as MANAGE is: a revoke mid-request cannot still change the terms
            raise Forbidden(
                "Changing the default commission terms needs clients.business_metrics too.", "permission_denied"
            )
        row = current()
        # guard: unscoped-ok: the single Settings row, locked by the service that writes it
        row = FinanceSettings.objects.select_for_update().get(pk=row.pk)
        if version is None:
            raise VersionRequired("Name the version this change was made on.", "version_required")
        if version != row.version:
            raise StaleVersion()
        require_listed(values.get("commission_currency"), "commission_terms.currency", kept=row.commission_currency)
        changed = sorted(name for name, value in values.items() if getattr(row, name) != value)
        if not changed:
            return row
        rbac.require_session(actor, request)
        accounts.require_step_up(getattr(request, "staff_session", None), PURPOSE)
        for name in changed:
            setattr(row, name, values[name])
        row.updated_by = actor
        row.version += 1
        row.save()
        audit.record(
            "finance.settings_changed",
            actor=actor,
            target_type="finance_settings",
            target_id=row.pk,
            request=request,
            details={"fields": changed},  # names only: never a rate, an amount or a band
        )
    return row
