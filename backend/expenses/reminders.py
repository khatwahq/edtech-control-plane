"""Reminders before a vendor's due date, in the Inbox and by email (``notifications``): never Telegram and never an
amount, for whoever may read expenses and Owners. The due dates and the cycle an expense pays are ``billing``'s.

**The reminder** (``finance.vendor_due``) opens ``LEAD_DAYS`` before an unpaid due date, once for each vendor and date.
**The overdue one** (``finance.vendor_overdue``) replaces it when ``OVERDUE_AFTER_DAYS`` have passed since that date
and still no expense of its cycle is recorded: a few days, because expenses are typed in by hand after the charge. It
follows a reminder only, so a due day entered today never makes last month overdue.

Both clear when an expense of the cycle is recorded (in that transaction), and at the next daily run when the vendor
is switched off, its due day changes, or the next cycle starts: an expense then pays the next date. A payment that is
reversed brings the reminder back.

Lock order (DEVELOPMENT.md): the vendor (step 2f), then its alerts (step 2d), then the audit events."""

from __future__ import annotations

from datetime import date, timedelta

from django.db import transaction

from audit import services as audit
from finance.services import cairo_today
from notifications import services as alerts
from notifications.models import Alert, Severity, Subject

from . import billing
from .models import VIEW, Billing, Expense, Vendor

# Proposed defaults, not yet confirmed by the owner.
LEAD_DAYS = {Billing.SUBSCRIPTION: 3, Billing.POSTPAID: 3, Billing.YEARLY: 30}
OVERDUE_AFTER_DAYS = 3

DUE = "finance.vendor_due"
OVERDUE = "finance.vendor_overdue"
LINK = "/finance/vendors"


def dedupe(kind: str, vendor_id, due: date) -> str:
    return f"{kind}:{vendor_id}:{due}"


def _wanted(vendor: Vendor, today: date) -> dict[str, date]:
    """alert kind -> the due date it is about, for the alerts that belong open today."""
    if not billing.has_due_date(vendor):
        return {}
    # guard: unscoped-ok: system check of the locked vendor's newest expense; nothing of it is shown
    last = billing.newest_expenses(Expense.objects.all(), [vendor]).get(vendor.pk)
    due = billing.coming(vendor, today)
    if today >= billing.cycle_start(vendor, due):
        unpaid = last is None or last.spent_on < billing.cycle_start(vendor, due)
        return {DUE: due} if unpaid and today >= due - timedelta(days=LEAD_DAYS[vendor.billing]) else {}
    past = billing.previous(vendor, due)
    if last is not None and last.spent_on >= billing.cycle_start(vendor, past):
        return {}
    # guard: unscoped-ok: system check: whether the reminder of this vendor and date was ever opened
    if not Alert.objects.filter(dedupe=dedupe(DUE, vendor.pk, past)).exists():
        return {}
    return {DUE if today <= past + timedelta(days=OVERDUE_AFTER_DAYS) else OVERDUE: past}


def _clear(vendor: Vendor, wanted: dict[str, date]) -> None:
    keep = {dedupe(kind, vendor.pk, due) for kind, due in wanted.items()}
    # guard: unscoped-ok: system path; the open reminders of the locked vendor
    found = Alert.objects.filter(kind__in=(DUE, OVERDUE), dedupe__contains=f":{vendor.pk}:", resolved_at__isnull=True)
    for key in sorted(found.values_list("dedupe", flat=True)):
        if key not in keep:
            alerts.resolve_alert(key)


def expense_recorded(vendor: Vendor) -> None:
    """In the transaction that records an expense of ``vendor`` (locked), before its audit event: clears what it paid.
    Opens nothing."""
    _clear(vendor, _wanted(vendor, cairo_today()))


def _open(vendor: Vendor, kind: str, due: date) -> None:
    overdue = kind == OVERDUE
    if overdue:
        text = f"{vendor.name} was due on {due} and no expense is recorded for it yet."
    else:
        text = f"{vendor.name} is due on {due}."
    alerts.open_alert(
        kind,
        Severity.WARNING if overdue else Severity.INFO,
        subject_type=Subject.PANEL,
        text=text,
        dedupe=dedupe(kind, vendor.pk, due),
        audience=VIEW,
        link=LINK,
    )


def remind(today: date | None = None) -> None:
    """Daily: opens and clears the reminders of every vendor. Idempotent: a reminder already open sends nothing."""
    today = today or cairo_today()
    # guard: unscoped-ok: system sweep by the beat; ids only
    due = set(Vendor.objects.filter(active=True, due_day__isnull=False).values_list("pk", flat=True))
    # guard: unscoped-ok: the same, for a vendor that has no due date any more
    left = Alert.objects.filter(kind__in=(DUE, OVERDUE), resolved_at__isnull=True).values_list("dedupe", flat=True)
    for pk in sorted({str(pk) for pk in due} | {key.split(":")[1] for key in left}):
        with transaction.atomic(), audit.batch():
            # guard: unscoped-ok: the vendor the sweep found, locked as a recorded expense locks it
            vendor = Vendor.objects.select_for_update(no_key=True).get(pk=pk)
            wanted = _wanted(vendor, today)
            _clear(vendor, wanted)
            for kind, day in wanted.items():
                _open(vendor, kind, day)
