"""The invoice, the client and the month of a finance alert, for ``notifications.details``: read now, with the
reader's finance permission, by the ids the alerts' dedupe values hold.

``invoice``: ``{id, number, status, line_kinds, due_on, days_late, currency, exponent, total_minor, commission}``.
``days_late`` is ``invoices.days_overdue``, finance's one answer to "how late is it". ``total_minor`` follows the
invoice list's rule (design/finance.md §7.1): null with ``commission`` ``"hidden"`` when the total would reveal the
client's sales to someone without ``clients.business_metrics``.

``client``: a finance reader sees the name of a client with a contract on every finance page, so they see it here too
without a fleet permission."""

from __future__ import annotations

import re
import uuid

from django.db.models import Prefetch

from . import charges, corrections, invoices, monthly, overdue, sales, sales_reconciliation, sales_totals, settlement
from .models import READERS, SALES_LINES, Contract, Invoice, InvoiceLine
from .server_costs import cairo_today, exponent

BUSINESS = "clients.business_metrics"
INVOICE_KINDS = (overdue.OVERDUE_KIND, overdue.PROPOSAL_KIND, corrections.KIND)
KINDS = (
    *INVOICE_KINDS,
    charges.WAITING_KIND,
    monthly.MISSING,
    monthly.CONFLICT,
    sales.CONFLICT,
    sales.GAP,
    sales.OTHER_SERVER,
    sales_totals.CONFLICT,
    sales_reconciliation.MISMATCH,
    sales_reconciliation.PENDING,
    sales_reconciliation.CHECKS,
    sales_reconciliation.UNDELIVERED,
)
_MONTH = re.compile(r":(\d{4}-(?:0[1-9]|1[0-2]))(?::|$)")  # "<kind>:<id>:2026-11[:...]"


def _invoice_id(alert) -> uuid.UUID | None:
    if alert.kind not in INVOICE_KINDS:
        return None
    try:
        return uuid.UUID(alert.dedupe.rpartition(":")[2])
    except ValueError:
        return None


def _invoice(row: Invoice, sales_shown: bool, today) -> dict:
    kinds = list(dict.fromkeys(line.kind for line in row.scoped_lines))
    has_commission = any(kind in SALES_LINES for kind in kinds)
    hidden = has_commission and not sales_shown
    return {
        "id": str(row.pk),
        "number": row.number,
        "status": row.status,
        "line_kinds": kinds,
        "due_on": row.due_on,
        "days_late": invoices.days_overdue(row, today),
        "currency": row.currency,
        "exponent": exponent(row.currency),
        "total_minor": None if hidden else row.total_minor,
        "commission": ("hidden" if hidden else "shown") if has_commission else "none",
    }


def resolve(user, held, alerts) -> dict:
    key = next((key for key in READERS if key in held), None)
    if key is None:
        return {}
    wanted = {alert.pk: pk for alert in alerts if (pk := _invoice_id(alert)) is not None}
    rows = {}
    if wanted:
        lines = InvoiceLine.objects.for_user(user, key).order_by("position")
        found = Invoice.objects.for_user(user, key).filter(pk__in=set(wanted.values()))
        found = settlement.with_settlement(found)  # what days_overdue reads, for every invoice at once
        # guard: unscoped-ok: the lines come from for_user, two lines up
        found = found.prefetch_related(Prefetch("lines", queryset=lines, to_attr="scoped_lines"))
        rows = {row.pk: row for row in found}
    clients = Contract.objects.for_user(user, key).filter(client_id__in={alert.subject_id for alert in alerts})
    names = dict(clients.values_list("client_id", "client__name"))
    today, sales_shown = cairo_today(), BUSINESS in held
    details = {}
    for alert in alerts:
        row = rows.get(wanted.get(alert.pk))
        month = _MONTH.search(alert.dedupe)
        name = names.get(alert.subject_id)
        details[alert.pk] = {
            "client": {"id": str(alert.subject_id), "name": name} if name else None,
            "invoice": _invoice(row, sales_shown, today) if row is not None else None,
            "period": f"{row.period:%Y-%m}" if row is not None else month[1] if month else None,
        }
    return details


RESOLVERS = [{"kinds": KINDS, "resolve": resolve}]
