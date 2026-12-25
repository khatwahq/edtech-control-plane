"""An issued invoice whose month has newer numbers: "corrected after invoicing" (design/finance.md §2.4).

**A state, not a document.** For each issued or overdue invoice with a commission line, what those lines would be from
the newest accepted data of its month is compared with what was issued. A difference is recorded (``InvoiceCorrection``,
append-only), shown and alerted, and a person decides. Nothing here changes an invoice, a draft or an amount to pay.

**What is worked out again** is each issued commission line, by itself: its own contract version (append-only terms),
its own days, its minimum and its cap.

- **A share of the sales:** from the month's accepted report. A student band keeps the student count the line was
  issued with: that count is no part of the signed report.
- **An amount per order:** from the signed events, checked against the newest signed totals (``finance.orders``). The
  orders the line did not bill are added, unless another issued invoice billed them. Its reversed orders are given
  back by themselves (``finance.order_credits``), so they are no difference; what an added order costs is worked out
  beside them, after the minimum and the cap. A line from before ``BilledOrder`` (finance migration 0026) gets no such
  credit, so there the whole count is compared.
- **A flat amount** never differs.

**Nothing is found from data in doubt.** While a conflict of the accepted report's version is not resolved, the totals
do not match the events, or anything is in another currency than the invoice's, the state stays as it was. A
difference is one of money: other sales under the same minimum or over the same cap are none.

**Never twice.** A settled difference counts as invoiced from then on (``settled_minor``); so does one settled on an
invoice of the same month that was voided since: its adjustment is charged whatever happens to that invoice.

**The state** of an invoice is its newest row's: ``open``, ``cleared`` (the difference is gone), or what a person
made of it (``CorrectionClosing``): ``settled`` or ``dismissed``. After a settlement any new difference opens it again;
after a dismissal, any difference other than the one dismissed does.

**One alert per invoice** (``finance.invoice_corrected``), for ``finance.manage`` holders and Owners: opened with new
data only, closed with the state. While it is open, more new data is counted on it and sends no second message.

**When.** The ingest of a report or of totals and the resolution of a conflict look at that month (``evaluate``, under
the client's lock they hold). The beat (``evaluate_all``) looks at the invoices of the last 13 months whose data is no
longer the data they were issued from; it takes a lock only where something is to be written.

**A finding never stops the data it is about.** ``evaluate`` works in its own savepoint: an error in it is undone and
logged, and the report, the totals or the resolution is stored all the same. The beat looks again, and there one invoice
that fails does not stop the others. Only the database's own trouble (a deadlock, a lock timeout, a lost connection)
goes on to the caller, whose transaction it is: the agent sends its report again.

Lock order: the actor (step 1), the ``Client`` row (step 2b), then the session (step 3), the step-up, the writes, the
alert (step 2d) and the audit event (last). Every write of a correction, a credit note, an adjustment and an invoice
holds the client's lock.
"""

from __future__ import annotations

import logging
import traceback
from dataclasses import dataclass
from datetime import datetime

from django.db import OperationalError, transaction
from django.db.models import Count, Exists, F, OuterRef, Q, Subquery, Sum
from django.db.models.functions import Coalesce
from django.utils import timezone

from accounts import services as accounts
from audit import services as audit
from fleet.models import Client
from notifications import services as alerts
from notifications.models import Severity, Subject
from rbac import services as rbac

from . import commission, invoices, monthly, order_credits, orders, overdue
from .exceptions import Conflict, Forbidden, Invalid, NotFound, StaleVersion, VersionRequired
from .models import (
    MANAGE,
    REASON_MAX,
    Adjustment,
    BilledOrder,
    ContractVersion,
    CorrectionClosing,
    CreditNote,
    Invoice,
    InvoiceCorrection,
    InvoiceLine,
    MonthlyReport,
    MonthlyReportCandidate,
    SalesEvent,
    SalesTotalsReport,
)
from .server_costs import cairo_today, exponent

logger = logging.getLogger(__name__)
KIND = "finance.invoice_corrected"
BUSINESS = "clients.business_metrics"
MONTHS = 13  # how far back the beat looks, as the sales reconciliation's
LIVE = (Invoice.Status.ISSUED, Invoice.Status.OVERDUE)
Outcome = CorrectionClosing.Outcome
OPEN, CLEARED = "open", "cleared"
STATES = (OPEN, Outcome.SETTLED.value, Outcome.DISMISSED.value, CLEARED)


def dedupe_of(invoice_id) -> str:
    return f"{KIND}:{invoice_id}"


# --- what the lines would be now -------------------------------------------------------------------------------------


@dataclass
class Figures:
    """An invoice's commission lines together, as issued and from the newest data."""

    sales_invoiced_minor: int | None = None
    sales_now_minor: int | None = None
    orders_invoiced: int | None = None
    orders_now: int | None = None
    invoiced_minor: int = 0
    now_minor: int = 0
    order_credits_minor: int = 0
    settled_minor: int = 0
    report: MonthlyReport | None = None
    sales_totals: SalesTotalsReport | None = None

    @property
    def difference_minor(self) -> int:
        given = self.invoiced_minor + self.order_credits_minor + self.settled_minor
        return self.now_minor - given

    def numbers(self) -> dict:
        kept = {key: value for key, value in vars(self).items() if key not in ("report", "sales_totals")}
        return {**kept, "difference_minor": self.difference_minor}


def commission_lines(invoice: Invoice) -> list[InvoiceLine]:
    # guard: unscoped-ok: system read of the lines the service issued; what is shown is checked by the views
    rows = InvoiceLine.objects.filter(invoice=invoice, kind=InvoiceLine.Kind.COMMISSION)
    return list(rows.select_related("invoice").order_by("position"))


def _settled(invoice: Invoice) -> int:
    """The differences settled so far: this invoice's, and those of the month's voided invoices in its currency."""
    # guard: unscoped-ok: system read of what the service recorded
    rows = InvoiceCorrection.objects.filter(closing__outcome=Outcome.SETTLED).filter(
        Q(invoice=invoice)
        | Q(
            invoice__client_id=invoice.client_id,
            invoice__period=invoice.period,
            invoice__currency=invoice.currency,
            invoice__status=Invoice.Status.VOID,
        )
    )
    return int(rows.aggregate(total=Sum("difference_minor"))["total"] or 0)


def _in_doubt(report: MonthlyReport) -> bool:
    """Whether another report claims to be this version and nobody has chosen yet. An older version's conflict does not
    matter any more: the newer report settled the numbers (``finance.conflicts``)."""
    # guard: unscoped-ok: system read of the month's conflict
    claims = MonthlyReportCandidate.objects.filter(client_id=report.client_id, period=report.period)
    return claims.filter(version__gte=report.version, state=MonthlyReportCandidate.State.OPEN).exists()


def figures_of(invoice: Invoice, lines: list[InvoiceLine]) -> Figures | None:
    """The invoice's commission lines from the newest data, or ``None`` while that data cannot be relied on."""
    found = Figures(settled_minor=_settled(invoice))
    days = None
    for line in lines:
        found.invoiced_minor += line.amount_minor
        model = line.basis["model"]
        if model in (commission.FLAT,):
            found.now_minor += line.amount_minor
        elif model in (commission.PER_ORDER,):
            if found.sales_totals is None:
                found.sales_totals = orders.current_totals(invoice.client_id, invoice.period)
                if orders.problem_of(found.sales_totals, closed=True):
                    return None
            if not _add_orders(found, line):
                return None
        else:
            if found.report is None:
                found.report = invoices.accepted_report(invoice.client, invoice.period)
                if found.report is None or _in_doubt(found.report):
                    return None
                days = invoices.report_days(found.report)
            if not _add_share(found, line, days):
                return None
    return found


def _version_of(line: InvoiceLine) -> ContractVersion:
    # guard: unscoped-ok: the append-only version, with its terms, the line was billed under
    return ContractVersion.objects.select_related("commission_terms").get(pk=line.basis["version_id"])


def _add_share(found: Figures, line: InvoiceLine, days: list) -> bool:
    first, last = order_credits.billed_days(line)
    basis = line.basis
    month = commission.Month(
        first=first,
        last=last,
        month_days=basis["month_days"],
        contract_currency=line.invoice.currency,
        days=days,
        student_count=basis.get("student_count"),
        count_source=basis.get("count_source"),
    )
    result = commission.compute(invoices.terms_of(_version_of(line)), month)
    if result.amount_minor is None:
        return False
    found.now_minor += result.amount_minor
    found.sales_invoiced_minor = (found.sales_invoiced_minor or 0) + basis["base_minor"]
    found.sales_now_minor = (found.sales_now_minor or 0) + result.basis["base_minor"]
    return True


def _add_orders(found: Figures, line: InvoiceLine) -> bool:
    invoice, basis = line.invoice, line.basis
    first, last = order_credits.billed_days(line)
    held = orders.count(found.sales_totals, first, last, invoice.currency)
    if held.other_currency:
        return False
    billed = basis["order_count"]
    # guard: unscoped-ok: system read of the orders issued invoices billed
    own = BilledOrder.objects.filter(line=line)
    if billed and not own.exists():  # issued before its orders were recorded: no automatic credit, so all of it
        count, credit = held.count, 0
    else:
        reversed_count = order_credits.reversed_by_line(invoice.client_id, line=line).get(line.pk, 0)
        credit = -order_credits.reduction(line, reversed_count)
        # guard: unscoped-ok: system read of the orders issued invoices billed
        others = BilledOrder.objects.filter(line__invoice__client_id=invoice.client_id, line__invoice__status__in=LIVE)
        # guard: unscoped-ok: of the orders counted now, those neither this line nor another issued one billed
        added = SalesEvent.objects.filter(pk__in=held.events).exclude(order_ref__in=own.values("event__order_ref"))
        added = added.exclude(pk__in=others.exclude(line=line).values("event_id"))
        count = billed - reversed_count + added.count()
    terms = _version_of(line).commission_terms
    amount, _limits = commission.per_order_amount(
        count=count,
        per_order_minor=basis["per_order_minor"],
        minimum_minor=terms.minimum_minor,
        cap_minor=terms.cap_minor,
        days=basis["days"],
        month_days=basis["month_days"],
    )
    found.now_minor += amount
    found.order_credits_minor += credit
    found.orders_invoiced = (found.orders_invoiced or 0) + billed
    found.orders_now = (found.orders_now or 0) + count
    return True


# --- finding ---------------------------------------------------------------------------------------------------------


def latest(invoice: Invoice) -> InvoiceCorrection | None:
    # guard: unscoped-ok: system read of the invoice's newest correction, by the service that writes them
    rows = InvoiceCorrection.objects.filter(invoice=invoice).select_related("closing")
    return rows.order_by("-number").first()


def closing_of(row: InvoiceCorrection) -> CorrectionClosing | None:
    return getattr(row, "closing", None)  # a missing one-to-one row raises an AttributeError too


def state_of(row: InvoiceCorrection) -> str:
    closing = closing_of(row)
    if closing is not None:
        return closing.outcome
    return OPEN if row.difference_minor else CLEARED


def _is_new(held: InvoiceCorrection | None, found: Figures) -> bool:
    """Whether ``found`` says something the newest row does not. While it is open, any other number (what a person
    decides on is what the screen shows); once decided, only another difference than the one decided on."""
    if held is None:
        return found.difference_minor != 0
    state = state_of(held)
    if state == OPEN:
        return any(getattr(held, key) != value for key, value in found.numbers().items())
    decided = held.difference_minor if state == Outcome.DISMISSED else 0
    return found.difference_minor != decided


def evaluate(client: Client, period) -> None:
    """Records what changed for the month's issued invoice, if anything did. The caller holds the client's row lock,
    and stores its own data whatever happens here (see "A finding never stops the data it is about")."""
    invoice = None
    try:
        with transaction.atomic(), audit.batch():
            invoice = _invoice_of(client, period)
            if invoice is not None:
                _find(invoice)
    except OperationalError:
        raise
    except Exception as exc:
        _failed(invoice, exc)


def _failed(invoice: Invoice | None, exc: Exception) -> None:
    """The invoice's id, the kind of error and where: never its message, which can hold a row with its amounts."""
    ours = [frame for frame in traceback.extract_tb(exc.__traceback__) if "/finance/" in frame.filename]
    where = f"{ours[-1].name}:{ours[-1].lineno}" if ours else "?"
    logger.error(
        "looking for a correction of invoice %s failed (%s in %s); the next check tries again",
        invoice.pk if invoice is not None else "?",
        type(exc).__name__,
        where,
    )


def _invoice_of(client: Client, period) -> Invoice | None:
    # guard: unscoped-ok: system read by the ingest and the beat; at most one such invoice (a partial unique index)
    rows = Invoice.objects.filter(client=client, period=period, charges_only=False, status__in=LIVE)
    return rows.select_related("client").first()


def _find(invoice: Invoice) -> None:
    lines = commission_lines(invoice)
    if not lines:
        return
    found = figures_of(invoice, lines)
    held = latest(invoice)
    if found is None or not _is_new(held, found):
        return
    now = timezone.now()
    was_open = held is not None and state_of(held) == OPEN
    same = was_open and held.difference_minor == found.difference_minor
    # guard: unscoped-ok: system write under the client's lock
    row = InvoiceCorrection.objects.create(
        invoice=invoice,
        number=held.number + 1 if held is not None else 1,
        report=found.report,
        sales_totals=found.sales_totals,
        since=held.since if was_open else now,
        found_at=held.found_at if same else now,
        **found.numbers(),
    )
    if row.difference_minor:
        _alert(invoice)
    else:
        clear(invoice)
    audit.record(
        "finance.invoice_correction_found",
        actor=audit.SYSTEM,
        target_type="invoice",
        target_id=invoice.pk,
        details={
            "correction_id": str(row.pk),
            **_ids(invoice),
            "differs": row.difference_minor != 0,
            "report_id": str(row.report_id) if row.report_id else None,
            "report_version": row.report.version if row.report_id else None,
            "sales_totals_id": str(row.sales_totals_id) if row.sales_totals_id else None,
        },
    )


def _ids(invoice: Invoice) -> dict:
    return {
        "invoice_id": str(invoice.pk),
        "client_id": str(invoice.client_id),
        "number": invoice.number,
        "period": f"{invoice.period:%Y-%m}",
    }


def _alert(invoice: Invoice) -> None:
    alerts.open_alert(
        KIND,
        Severity.WARNING,
        subject_type=Subject.CLIENT,
        subject_id=invoice.client_id,
        text=f"The numbers of {invoice.client.name} for {invoice.period:%Y-%m} changed after its invoice was issued. "
        "Compare them, then settle or dismiss the difference.",
        dedupe=dedupe_of(invoice.pk),
        audience=MANAGE,
        link=overdue.finance_link(invoice.client_id),
    )


def clear(invoice: Invoice) -> None:
    """Resolves the invoice's alert, in the caller's transaction (the difference is gone, decided on, or the invoice is
    void). Nothing to resolve is fine."""
    alerts.resolve_alert(dedupe_of(invoice.pk))


def _due(oldest) -> list[Invoice]:
    """The invoices the beat works out again: their month's newest report or totals are not the ones they were issued
    from, or something is recorded already. In a fixed number of queries."""
    # guard: unscoped-ok: system read by the beat job
    rows = Invoice.objects.filter(period__gte=oldest, charges_only=False, status__in=LIVE).select_related("client")
    held = {row.pk: row for row in rows.order_by("period", "id")}
    # guard: unscoped-ok: system read by the beat job
    lines = InvoiceLine.objects.filter(invoice__in=rows, kind=InvoiceLine.Kind.COMMISSION).order_by()
    # guard: unscoped-ok: system read by the beat job
    reports = MonthlyReport.objects.filter(period__gte=oldest, state=MonthlyReport.State.ACCEPTED).order_by()
    accepted = {(client, period): str(pk) for client, period, pk in reports.values_list("client_id", "period", "pk")}
    # guard: unscoped-ok: system read by the beat job
    totals = SalesTotalsReport.objects.filter(period__gte=oldest)
    totals = totals.order_by("client_id", "period", "-received_at", "-generated_at").distinct("client_id", "period")
    counted = {(client, period): str(pk) for client, period, pk in totals.values_list("client_id", "period", "pk")}
    # guard: unscoped-ok: system read by the beat job
    recorded = InvoiceCorrection.objects.filter(invoice__period__gte=oldest).order_by()
    months = set(recorded.values_list("invoice__client_id", "invoice__period"))  # a voided invoice's count too
    due = set()
    for invoice_id, basis in lines.values_list("invoice_id", "basis"):
        invoice = held.get(invoice_id)
        if invoice is None:  # issued between the two reads: the next run
            continue
        month = (invoice.client_id, invoice.period)
        model = basis.get("model")  # one that cannot be read is worked out too: its error is that invoice's own
        if model in (commission.PER_ORDER,):
            changed = counted.get(month) != basis.get("sales_totals_id")
        elif model in (commission.FLAT,):
            changed = False
        else:
            changed = accepted.get(month) != basis.get("report_id")
        if changed or month in months:
            due.add(invoice_id)
    return [row for pk, row in held.items() if pk in due]


def evaluate_all(now: datetime | None = None) -> int:
    """Beat: how many invoices had something to record. A lock and a transaction only for those; one that fails is
    logged and does not stop the others."""
    oldest = monthly.month_start(cairo_today(now))
    for _ in range(MONTHS):
        oldest = monthly.previous_month(oldest)
    written = 0
    for invoice in _due(oldest):
        try:
            found = figures_of(invoice, commission_lines(invoice))
            if found is None or not _is_new(latest(invoice), found):
                continue
            with transaction.atomic(), audit.batch():
                # guard: unscoped-ok: system path; the lock the ingests and the invoice writes take
                client = Client.objects.select_for_update(no_key=True).get(pk=invoice.client_id)
                held = _invoice_of(client, invoice.period)  # read again under the lock: it may be void by now
                if held is not None:
                    _find(held)
            written += 1
        except Exception as exc:  # one invoice that fails must not stop the others
            _failed(invoice, exc)
    return written


# --- closing (a person) ----------------------------------------------------------------------------------------------


def _require(permissions: dict) -> None:
    if MANAGE not in permissions:
        raise Forbidden(f"You need the {MANAGE} permission.", "permission_denied")
    if BUSINESS not in permissions:  # as crediting an invoice with a commission line: the refusals tell the difference
        raise Forbidden(
            f"This decision is about a client's sales: you also need the {BUSINESS} permission.",
            "business_numbers_hidden",
        )


@audit.refusals("finance.invoice_correction_closed", target_type="invoice")
def may_close(actor, *, request=None) -> None:
    _require(rbac.effective_permissions(actor))


def version_of(invoice_id) -> int:
    """What a decision names: it grows with each finding and each decision, so nobody decides on older figures."""
    # guard: unscoped-ok: a count on an invoice the caller may read, or named under finance.manage
    rows = InvoiceCorrection.objects.filter(invoice_id=invoice_id)
    return rows.count() + rows.filter(closing__isnull=False).count()


def _document(client: Client, row: InvoiceCorrection, credit_note, adjustment) -> dict:
    """The credit note or the adjustment named, checked: the triggers check the same again."""
    if credit_note is not None:
        # guard: unscoped-ok: the credit note the caller named, of this client only
        note = CreditNote.objects.filter(pk=credit_note, invoice__client=client).first()
        named, sign = {"credit_note": note}, -1
    else:
        # guard: unscoped-ok: the adjustment the caller named, of this client only
        note = Adjustment.objects.filter(pk=adjustment, client=client).first()
        named, sign = {"adjustment": note}, 1
    if note is None:
        raise Invalid("Name a credit note or an adjustment of this client.", "unknown_document")
    if note.currency != row.invoice.currency:
        raise Conflict("This document is in another currency than the invoice.", "document_other_currency")
    if note.created_at <= row.found_at:
        raise Conflict("This document was made before the difference was found.", "document_too_old")
    if credit_note is not None and note.for_reversed_orders:
        raise Conflict("This credit note is for reversed orders, which are counted already.", "document_for_orders")
    if (sign * note.amount_minor > 0) != (row.difference_minor > 0):
        raise Conflict(
            "Too little was invoiced: name an adjustment above zero."
            if row.difference_minor > 0
            else "Too much was invoiced: name a credit note, or an adjustment below zero.",
            "document_wrong_direction",
        )
    # guard: unscoped-ok: whether the document named has settled a correction already
    if CorrectionClosing.objects.filter(**named).exists():
        raise Conflict("This document has settled another correction.", "document_used")
    return named


@audit.refusals("finance.invoice_correction_closed", target_type="invoice")
def close(
    actor, invoice_id, *, outcome, version: int | None, credit_note=None, adjustment=None, reason=None, request=None
) -> CorrectionClosing:
    """A person's decision on the invoice's open correction: ``settled`` by one document they name, or ``dismissed``
    with a reason. It makes no document and moves no money."""
    reason = (reason or "").strip()
    if outcome not in Outcome.values:
        raise Invalid("Choose settled or dismissed.", "invalid_outcome")
    if outcome == Outcome.SETTLED and ((credit_note is None) == (adjustment is None) or reason):
        raise Invalid("Name one credit note or one adjustment, and no reason.", "document_required")
    if outcome == Outcome.DISMISSED:
        if credit_note is not None or adjustment is not None:
            raise Invalid("A dismissal names no document.", "document_not_allowed")
        if not reason:
            raise Invalid("Give the reason.", "reason_required")
        if len(reason) > REASON_MAX:
            raise Invalid(f"At most {REASON_MAX} characters.", "too_long")
    with transaction.atomic(), audit.batch():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions)
        # guard: unscoped-ok: the invoice the caller named; the caller holds finance.manage (scope all)
        client_id = Invoice.objects.filter(pk=invoice_id).values_list("client_id", flat=True).first()
        if client_id is None:
            raise NotFound("This invoice does not exist.", "not_found")
        # guard: unscoped-ok: the invoice's client, locked (step 2b): every write below and in the ingest holds it
        client = Client.objects.select_for_update(no_key=True).get(pk=client_id)
        # guard: unscoped-ok: the invoice named, read under its client's lock
        invoice = Invoice.objects.get(pk=invoice_id)
        if version is None:
            raise VersionRequired("Name the version this decision was made on.", "version_required")
        if version != version_of(invoice.pk):
            raise StaleVersion()
        row = latest(invoice)
        if row is None or invoice.status not in LIVE or state_of(row) != OPEN:
            raise Conflict("This invoice has no open correction.", "correction_not_open")
        named = _document(client, row, credit_note, adjustment) if outcome == Outcome.SETTLED else {}
        rbac.require_session(actor, request)
        accounts.require_step_up(getattr(request, "staff_session", None), invoices.PURPOSE)
        # guard: unscoped-ok: the write of the decision, under the client's lock
        closing = CorrectionClosing.objects.create(
            correction=row, outcome=outcome, reason=reason, closed_by=actor, closed_at=timezone.now(), **named
        )
        clear(invoice)
        audit.record(
            "finance.invoice_correction_closed",
            actor=actor,
            target_type="invoice",
            target_id=invoice.pk,
            request=request,
            details={  # never an amount, nor the reason (free text)
                "correction_id": str(row.pk),
                "closing_id": str(closing.pk),
                **_ids(invoice),
                "outcome": closing.outcome,
                "credit_note_id": str(closing.credit_note_id) if closing.credit_note_id else None,
                "adjustment_id": str(closing.adjustment_id) if closing.adjustment_id else None,
                "reason_given": bool(reason),
            },
        )
    return closing


# --- reading ---------------------------------------------------------------------------------------------------------


def readable(user, permission: str):
    """The newest correction of each issued or overdue invoice, with its state's parts and ``decision_version``."""
    rows = InvoiceCorrection.objects.for_user(user, permission).filter(invoice__status__in=LIVE)
    # guard: unscoped-ok: subqueries on the same invoice as the scoped rows above
    every = InvoiceCorrection.objects.filter(invoice_id=OuterRef("invoice_id")).order_by()
    decided = every.filter(closing__isnull=False).values("invoice_id").annotate(n=Count("id")).values("n")
    rows = rows.filter(~Exists(every.filter(number__gt=OuterRef("number"))))
    rows = rows.annotate(decision_version=F("number") + Coalesce(Subquery(decided), 0))
    return rows.select_related("invoice__client", "report", "closing__credit_note", "closing__adjustment")


def in_state(rows, state: str):
    if state == OPEN:
        return rows.filter(closing__isnull=True).exclude(difference_minor=0)
    if state == CLEARED:
        return rows.filter(closing__isnull=True, difference_minor=0)
    return rows.filter(closing__outcome=state)


def data(row: InvoiceCorrection, sales: bool) -> dict:
    """A correction for the API. ``sales``: the reader holds ``clients.business_metrics``; without it every figure is
    null and ``figures`` says ``hidden``: each one tells the client's sales."""
    closing = closing_of(row)

    def shown(value):
        return value if sales else None

    return {
        "id": str(row.pk),
        "version": row.decision_version,
        "state": state_of(row),
        "since": row.since,
        "found_at": row.found_at,
        "currency": row.invoice.currency,
        "exponent": exponent(row.invoice.currency),
        "figures": "shown" if sales else "hidden",
        "invoiced": shown(
            {
                "sales_minor": row.sales_invoiced_minor,
                "orders": row.orders_invoiced,
                "commission_minor": row.invoiced_minor,
            }
        ),
        "now": shown(
            {
                "sales_minor": row.sales_now_minor,
                "orders": row.orders_now,
                "commission_minor": row.now_minor,
            }
        ),
        "order_credits_minor": shown(row.order_credits_minor),
        "settled_minor": shown(row.settled_minor),
        "difference_minor": shown(row.difference_minor),
        "report": {"id": str(row.report_id), "version": row.report.version} if row.report_id else None,
        "closed": _closing_data(closing, sales) if closing is not None else None,
    }


def _closing_data(closing: CorrectionClosing, sales: bool) -> dict:
    """The decision. The document's own amount, which may be another than the difference, is hidden as the figures are:
    it can tell the difference."""
    note, adjustment = closing.credit_note, closing.adjustment

    def amount(document):
        return document.amount_minor if sales else None

    return {
        "outcome": closing.outcome,
        "at": closing.closed_at,
        "by": str(closing.closed_by_id),
        "credit_note": {"id": str(note.pk), "number": note.number, "amount_minor": amount(note)}
        if note is not None
        else None,
        "adjustment": {"id": str(adjustment.pk), "amount_minor": amount(adjustment)}
        if adjustment is not None
        else None,
        "reason": closing.reason or None,
    }
