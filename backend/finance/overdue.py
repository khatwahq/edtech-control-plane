"""Overdue invoices: the warning and the suspension proposal (design/finance.md §4.5, §5, §7.3, §7.4), PR F6.

**Day 1 overdue.** When the daily sweep (``invoices.sweep_overdue``) finds an invoice overdue, it raises the warning
"invoice overdue" (kind ``finance.invoice_overdue``), one per invoice (its dedupe), for ``finance.view`` holders and
Owners only (the alert's audience), in-app and by email, never Telegram. The text names the client and the invoice
number: **never an amount**.

**N days overdue** (N = ``FinanceSettings.overdue_proposal_days``, read at each sweep; 30 by default): a **proposal**
to **Owners only** (audience ``notifications.models.OWNERS``: no permission reaches it), "Consider suspending
<client>: invoice <number> is N days overdue", linking to the client in the panel, where its Suspend action is (PR
3i). In-app and email, never Telegram. One per invoice; audited ``finance.suspension_proposal_opened`` (ids, the
number and the days; no amount).

**Never automatic.** Nothing here (or anywhere in ``finance``) suspends a client, signs a features file or changes
``Client.status``: an Owner who agrees uses the Suspend action, with its own permission, reason and step-up. An
import-linter contract keeps ``finance`` from importing ``features`` (where the suspend service lives) at all.

**Clearing.** Both alerts resolve in the transaction that voids the invoice, credits the rest of it, or links the
payment that pays the rest (``clear``, called by ``invoices.void``, ``invoices.credit`` and ``payment_links.link``).
An invoice whose credit notes and linked payments already cover its total is never warned about (``settled``): the
sweep reads what was paid in the same query that finds the invoice, and skips it if the invoice's version moved
meanwhile. If an unlink or a reversal reopens what is owed, the next sweep warns again.

**Dismissal** (``dismiss``): an Owner (the Owner role; no permission is enough) sets the proposal aside with a reason
(kept on a ``ProposalDismissal`` row, never audited, since it is free text), naming the alert's version (428
``version_required``, 409 ``stale_version``). Audited ``finance.suspension_proposal_dismissed``. No step-up: §5 asks
for none, and §7.2 asks one for money writes only; a dismissal moves no money and changes no client. The proposal
returns ``RETURN_AFTER_DAYS`` days after the dismissal if the invoice is still overdue (not before).

Lock order (DEVELOPMENT.md, "Lock order"): the actor (step 1), the ``Client`` row when the caller takes it (step 2b),
the invoice, then the session (step 3), the dismissal, the alerts (step 2d) and the audit events (last).
"""

from __future__ import annotations

import re
from datetime import date, timedelta

from django.db import transaction

from audit import services as audit
from fleet.models import Client
from notifications import services as alerts
from notifications.models import OWNERS, Alert, Severity, Subject
from rbac import services as rbac

from .exceptions import Conflict, Forbidden, Invalid, NotFound, StaleVersion, VersionRequired
from .models import REASON_MAX, VIEW, CreditNote, Invoice, ProposalDismissal
from .server_costs import cairo_today

OVERDUE_KIND = "finance.invoice_overdue"
PROPOSAL_KIND = "finance.suspension_proposal"
RETURN_AFTER_DAYS = 7  # design/finance.md §5: a dismissed proposal returns after 7 days if still overdue
_PROPOSAL_DEDUPE = re.compile(rf"^{re.escape(PROPOSAL_KIND)}:([0-9a-f-]{{36}})$")


def overdue_dedupe(invoice_id) -> str:
    return f"{OVERDUE_KIND}:{invoice_id}"


def proposal_dedupe(invoice_id) -> str:
    return f"{PROPOSAL_KIND}:{invoice_id}"


def finance_link(client_id) -> str:
    """The client's contracts in Finance (``/finance/contracts/<id>``, PR F5b), which finance readers can open: the
    warning's link until the client's finance page (F7) shows its invoices. A panel path (notifications 0003)."""
    return f"/finance/contracts/{client_id}"


def client_link(client_id) -> str:
    """The client in the panel (``/clients/<id>``: the Clients page with that client open, where its Suspend action
    is). A panel path, as an alert's link must be (notifications migration 0003)."""
    return f"/clients/{client_id}"


def fully_credited(invoice: Invoice) -> bool:
    """The invoice's credit notes cover its total: nothing is owed on it."""
    return settled(invoice, 0)


def settled(invoice: Invoice, paid_minor: int) -> bool:
    """Nothing is owed on the invoice: its credit notes and the payments linked to it (``paid_minor``, not reversed;
    ``finance.settlement``) cover its total."""
    # guard: unscoped-ok: system check of the invoice the caller holds locked; a flag only, never shown as a number
    notes = CreditNote.objects.filter(invoice=invoice).values_list("amount_minor", flat=True)
    return sum(notes) + paid_minor >= invoice.total_minor


def _client_name(client_id) -> str:
    # guard: unscoped-ok: the name of the invoice's client, for an alert text read by finance readers and Owners
    return Client.objects.filter(pk=client_id).values_list("name", flat=True).first() or "a client"


def _open_alert_of(dedupe: str) -> Alert | None:
    # guard: unscoped-ok: system path; whether the one open alert of this dedupe exists
    return Alert.objects.filter(dedupe=dedupe, resolved_at__isnull=True).first()


def returns_on(dismissed_on: date) -> date:
    """The first day a dismissed proposal may be raised again (if the invoice is still overdue)."""
    return dismissed_on + timedelta(days=RETURN_AFTER_DAYS)


def _dismissed_recently(invoice: Invoice, today: date) -> bool:
    # guard: unscoped-ok: system check of the invoice's last dismissal, under the invoice's lock
    last = ProposalDismissal.objects.filter(invoice=invoice).order_by("-dismissed_on").first()
    return last is not None and today < returns_on(last.dismissed_on)


def raise_alerts(invoice: Invoice, *, today: date, proposal_days: int, paid_minor: int = 0) -> None:
    """The sweep's step for one overdue invoice, inside its transaction and under the invoice's lock: the day-1
    warning (opened once; seen again on later days, which sends nothing), then the proposal from ``proposal_days``.
    An invoice nothing is owed on (credited, or paid by its linked payments: ``paid_minor``) is never warned about."""
    if invoice.status != Invoice.Status.OVERDUE or invoice.due_on is None or settled(invoice, paid_minor):
        return
    days = (today - invoice.due_on).days
    if days < 1:
        return
    name = _client_name(invoice.client_id)
    alerts.open_alert(
        OVERDUE_KIND,
        Severity.WARNING,
        subject_type=Subject.CLIENT,
        subject_id=invoice.client_id,
        text=f"Invoice {invoice.number} of {name} is overdue.",
        dedupe=overdue_dedupe(invoice.pk),
        audience=VIEW,
        link=finance_link(invoice.client_id),
    )
    if days < proposal_days or _dismissed_recently(invoice, today):
        return
    dedupe = proposal_dedupe(invoice.pk)
    already_open = _open_alert_of(dedupe) is not None
    alert = alerts.open_alert(  # seen again (already open): sends nothing and keeps the first text
        PROPOSAL_KIND,
        Severity.WARNING,
        subject_type=Subject.CLIENT,
        subject_id=invoice.client_id,
        text=f"Consider suspending {name}: invoice {invoice.number} is {days} days overdue.",
        dedupe=dedupe,
        audience=OWNERS,
        link=client_link(invoice.client_id),
    )
    if already_open:
        return
    audit.record(
        "finance.suspension_proposal_opened",
        actor=audit.SYSTEM,
        target_type="invoice",
        target_id=invoice.pk,
        details={
            "invoice_id": str(invoice.pk),
            "client_id": str(invoice.client_id),
            "number": invoice.number,
            "days_overdue": days,
            "alert_id": str(alert.pk),
        },
    )


def clear(invoice: Invoice) -> None:
    """Resolves the invoice's warning and proposal, in the caller's transaction (a void, the credit note that covers
    the rest, and once allocation exists, a payment that settles it). Nothing to resolve is fine."""
    alerts.resolve_alert(overdue_dedupe(invoice.pk))
    alerts.resolve_alert(proposal_dedupe(invoice.pk))


# --- dismissal (an Owner) -------------------------------------------------------------------------------------------


def _require_owner(actor) -> None:
    if not rbac.is_owner(actor):
        raise Forbidden("Only an Owner can dismiss a suspension proposal.", "owner_only")


# Checked by the view before it reads the request or looks anything up: a non-Owner gets 403 (audited), never a 400
# or a 404 that would say whether a proposal exists. The service checks again under its locks.
@audit.refusals("finance.suspension_proposal_dismissed", target_type="alert")
def may_dismiss(actor, *, request=None) -> None:
    _require_owner(actor)


def _reason(value) -> str:
    text = (value or "").strip()
    if not text:
        raise Invalid("Give the reason.", "reason_required")
    if len(text) > REASON_MAX:
        raise Invalid(f"At most {REASON_MAX} characters.", "too_long")
    return text


def proposal_invoice_id(alert: Alert) -> str | None:
    match = _PROPOSAL_DEDUPE.fullmatch(alert.dedupe) if alert.kind == PROPOSAL_KIND else None
    return match.group(1) if match else None


@audit.refusals("finance.suspension_proposal_dismissed", target_type="alert")
def dismiss(actor, alert_id, *, reason, version: int | None, request=None) -> ProposalDismissal:
    """Sets the proposal ``alert_id`` aside. It returns ``RETURN_AFTER_DAYS`` days later if the invoice is still
    overdue then."""
    reason = _reason(reason)
    with transaction.atomic(), audit.batch():
        actor, _permissions = rbac.lock_actor(actor)
        _require_owner(actor)
        # guard: unscoped-ok: the alert the caller named; the caller is an Owner (checked above), who sees every alert
        found = Alert.objects.filter(pk=alert_id, kind=PROPOSAL_KIND, audience=OWNERS).first()
        invoice_id = proposal_invoice_id(found) if found is not None else None
        if invoice_id is None:
            raise NotFound("This suspension proposal does not exist.", "not_found")
        # guard: unscoped-ok: the proposal's invoice, locked before its alert (lock order)
        invoice = Invoice.objects.select_for_update().get(pk=invoice_id)
        # guard: unscoped-ok: the proposal's alert, locked after its invoice (lock order step 2d)
        alert = Alert.objects.select_for_update(no_key=True).get(pk=found.pk)
        if version is None:
            raise VersionRequired("Name the version this decision was made on.", "version_required")
        if version != alert.version:
            raise StaleVersion()
        if alert.resolved_at is not None:
            raise Conflict("This proposal has already cleared.", "proposal_closed")
        rbac.require_session(actor, request)
        today = cairo_today()
        # guard: unscoped-ok: an Owner's write under the invoice's and the alert's locks
        row = ProposalDismissal.objects.create(
            invoice=invoice, alert_id=alert.pk, dismissed_by=actor, dismissed_on=today, reason=reason
        )
        alerts.resolve_alert(alert.dedupe)
        audit.record(
            "finance.suspension_proposal_dismissed",
            actor=actor,
            target_type="alert",
            target_id=alert.pk,
            request=request,
            details={  # never the reason (free text) nor an amount
                "invoice_id": str(invoice.pk),
                "client_id": str(invoice.client_id),
                "number": invoice.number,
                "alert_id": str(alert.pk),
                "dismissal_id": str(row.pk),
                "returns_on": returns_on(today).isoformat(),
            },
        )
    return row
