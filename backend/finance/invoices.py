"""Invoices and credit notes (design/finance.md §1.2, §4, §9.2, §11.3), PR F5a. No screen (F7), no delivery (F9).

**Drafts.** The beat on the 3rd (06:00 Cairo) builds one draft per client with a contract version in force during the
month that just closed (``generate_drafts``); a ``finance.manage`` holder builds or rebuilds one on purpose, with a
fresh step-up (``finance.invoice``). Lines: the base fee of each version in force (pro rata by days), its commission
when ``finance.commission`` gives one (else the reason is kept on the draft), and the client's open adjustments. No
tax line (§11.3). At most one contract invoice that is not void per (client, month): a partial unique index. The beat
rebuilds a draft only if no person adjusted it; an adjusted draft whose lines would change is marked ``newer_data``
instead. An issued invoice is never rebuilt.

**Service charges** (§4.6; ``finance.charges`` records them). A draft being built or rebuilt takes every open charge
of the client (not reversed, on no issued or overdue invoice) in its own currency, whatever day it was recorded.
Charges in a currency that is not the contract's go on a second, ``charges_only`` invoice of the month in that
currency: nothing is added or converted across currencies, and at most one invoice that is not void exists per
(client, month, currency). It has the contract version and payment terms of the month's contract invoice, and is
issued, voided, credited, swept and proposed about like any other. A month with no contract version in force gives no
invoice: the charges stay open, shown as pending, until a month with one is built. A client with no charge is billed
exactly as if none of this existed.

**Issue** (``finance.manage``, step-up ``finance.invoice``): refused while ``FINANCE_ISSUING_ENABLED`` is off (409
``issuing_disabled``). Gives the next gapless number of the year (``INV-<year>-0001``) from a counter row locked in
the same transaction, so a failed issue never burns a number; the due date (``issued_on`` + the contract version's
payment terms, or the Settings' value, copied onto the invoice); and the snapshot: the issued content as canonical
JSON with a random 32-byte salt, whose SHA-256 goes into ``finance.invoice_issued`` in the hash-chained audit log
(``manage.py finance_verify_invoices`` re-hashes every snapshot against it).

Only an up-to-date draft is issued: the lines are worked out again first (409 ``stale_draft``, and the draft is marked
``newer_data``). **Order credits** (§3.6; ``finance.order_credits``): the orders an issued per-order commission line
counted are recorded (``BilledOrder``), and one reversed later is given back on a later month's contract invoice.

**Void** (keeps its number) and **credit notes** (``CN-<year>-0001``; their sum never above the invoice's total):
``finance.manage``, step-up, a reason (kept on the row; the audit gets a code or nothing). **Adjustments**: a signed
amount with a reason added to a draft, the same way.

**Overdue** (``sweep_overdue``, daily): an issued invoice whose ``due_on`` has passed becomes ``overdue``; the API
exposes ``days_overdue``. One with nothing open (``finance.settlement``: paid by allocated payments, or credited) is
left alone, and is 0 days overdue. The same sweep raises the "invoice overdue" warning and, from
``FinanceSettings.overdue_proposal_days``, the suspension proposal (``finance.overdue``, PR F6); a void, or the credit
note or payment allocation that leaves nothing open, clears both in its own transaction.

Audit events carry ids, numbers, hashes, codes and flags: **never an amount** (§7.3).

Lock order (DEVELOPMENT.md, "Lock order"): the actor (step 1), the ``Client`` row (step 2b), the invoice, the
adjustments, the counter, then the session (step 3), the step-up, the writes and the audit event (last). The counter
is taken after every check, so a refused issue never holds it.
"""

from __future__ import annotations

import calendar
import hashlib
import json
import secrets
from dataclasses import dataclass
from datetime import date, timedelta
from itertools import zip_longest

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models.functions import TruncMonth
from django.utils import timezone

from accounts import services as accounts
from audit import services as audit
from fleet.models import Client
from monitoring.models import BusinessDay
from rbac import services as rbac

from . import commission, finance_settings, monthly, order_credits, orders, overdue, settlement
from . import monthly_schema as schema
from .exceptions import AuditedConflict, Conflict, Forbidden, Invalid, NotFound, StaleVersion, VersionRequired
from .models import (
    MANAGE,
    REASON_MAX,
    SALES_LINES,
    Adjustment,
    BilledOrder,
    ContractVersion,
    CreditNote,
    DocumentCounter,
    Invoice,
    InvoiceLine,
    MonthlyReport,
    Service,
    ServiceCharge,
)
from .serializers import MAX_MINOR
from .server_costs import cairo_today, exponent

PURPOSE = "finance.invoice"  # the step-up purpose (accounts.services.STEP_UP_PURPOSES)
INVOICE_SCHEMA = "edtech-invoice/1"
CREDIT_NOTE_SCHEMA = "edtech-credit-note/1"
SALT_BYTES = 32
Status = Invoice.Status
Kind = InvoiceLine.Kind
LIVE = (Status.ISSUED, Status.OVERDUE)  # issued and not void


def issuing_enabled() -> bool:
    """The issuing flag (``FINANCE_ISSUING_ENABLED``, on by default; §11.3): off only if the accountant asks."""
    return getattr(settings, "FINANCE_ISSUING_ENABLED", True) is True


# --- the month's contract versions -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Segment:
    version: ContractVersion
    first: date
    last: date

    @property
    def days(self) -> int:
        return (self.last - self.first).days + 1


def month_last(period: date) -> date:
    return period.replace(day=calendar.monthrange(period.year, period.month)[1])


def segments(client: Client, period: date) -> list[Segment]:
    """The client's contract versions in force during the month, each with its days in it, in date order."""
    return all_segments([client.pk], [period]).get((client.pk, period), [])


def all_segments(client_ids, periods: list[date]) -> dict[tuple, list[Segment]]:
    """``segments`` of several clients and months in one query, by ``(client id, month)``; none: no key. Each version
    comes with its contract and its commission terms."""
    # guard: unscoped-ok: system read of the clients' contracts by the service that bills them
    rows = ContractVersion.objects.filter(contract__client_id__in=client_ids)
    rows = rows.select_related("contract", "commission_terms").order_by(
        "contract__created_at", "contract_id", "starts_on"
    )
    contracts: dict = {}
    for version in rows:
        contracts.setdefault(version.contract_id, []).append(version)
    found: dict[tuple, list[Segment]] = {}
    for versions in contracts.values():
        for version, successor in zip_longest(versions, versions[1:]):
            contract = version.contract
            end = successor.starts_on - timedelta(days=1) if successor else contract.ends_on
            for period in periods:
                last = month_last(period)
                first = max(version.starts_on, period)
                stop = min(end, last) if end is not None else last
                if first <= stop:
                    found.setdefault((contract.client_id, period), []).append(Segment(version, first, stop))
    return {key: sorted(spans, key=lambda s: s.first) for key, spans in found.items()}


def accepted_report(client: Client, period: date) -> MonthlyReport | None:
    # guard: unscoped-ok: the client's accepted report of the month, read by the service that bills it
    return MonthlyReport.objects.filter(client=client, period=period, state=MonthlyReport.State.ACCEPTED).first()


def report_days(report: MonthlyReport) -> list[dict]:
    """The report's paid orders per day, from the exact bytes its server signed."""
    return schema.parse(bytes(report.payload))["days"]


def student_count(client: Client, period: date, source: str | None) -> int | None:
    """The chosen count (``students_total`` or ``active_30d``) on the month's last day that has one for the client
    (design/finance.md §11.1), from the agent's daily business numbers; None when no day of the month has it."""
    return student_counts([client.pk], [period], source).get((client.pk, period))


def student_counts(client_ids, periods: list[date], source: str | None) -> dict[tuple, int]:
    """``student_count`` of several clients and months in one query, by ``(client id, month)``; none: no key."""
    if source not in ("students_total", "active_30d") or not periods:
        return {}
    within = {"day__gte": min(periods), "day__lte": month_last(max(periods)), f"{source}__isnull": False}
    # guard: unscoped-ok: system read of one number by the commission calculation; never shown without permission
    days = BusinessDay.objects.filter(client_id__in=client_ids, **within).annotate(month=TruncMonth("day"))
    days = days.order_by("client_id", "month", "-day").distinct("client_id", "month")
    wanted = set(periods)
    return {
        (pk, month): count for pk, month, count in days.values_list("client_id", "month", source) if month in wanted
    }


def terms_of(version: ContractVersion) -> commission.Terms | None:
    row = getattr(version, "commission_terms", None)  # append-only; loaded with the version by ``all_segments``
    if row is None:
        return None
    return commission.Terms(
        model=row.model,
        currency=row.currency,
        rate_bp=row.rate_bp,
        minimum_minor=row.minimum_minor,
        cap_minor=row.cap_minor,
        bands=row.bands,
        tiers=row.tiers,
        per_order_minor=row.per_order_minor,
    )


# --- building a draft ------------------------------------------------------------------------------------------------


@dataclass
class Proposal:
    version: ContractVersion
    currency: str
    first: date
    last: date
    lines: list[dict]
    notes: list[str]
    report: MonthlyReport | None
    charges_only: bool = False


def open_charges(client: Client):
    """The client's service charges the next draft may carry: not reversed, and on no issued or overdue invoice (a
    void invoice's are open again)."""
    # guard: unscoped-ok: which charges an issued invoice carries, read by the service that bills them
    billed = InvoiceLine.objects.filter(charge__client=client, invoice__status__in=LIVE).values("charge_id")
    # guard: unscoped-ok: the client's charges not yet carried by an issued invoice, read by the service
    rows = ServiceCharge.objects.filter(client=client, reversal__isnull=True).exclude(pk__in=billed)
    return rows.order_by("created_at", "id")


_CHARGE_TEXT = {ServiceCharge.Kind.EXTRA_MINUTES: "{service}: {quantity:,} extra minutes, {day:%Y-%m-%d}"}
_SERVICE_TEXT = {
    ServiceCharge.Service.LMS: "LMS",
    ServiceCharge.Service.KHATWA_AI: "Khatwa AI",
    ServiceCharge.Service.VSTREAM: "vStream",
}


def _charge_line(charge: ServiceCharge) -> dict:
    return {
        "kind": Kind.CHARGE,
        "description": _CHARGE_TEXT[charge.kind].format(
            service=_SERVICE_TEXT[charge.service], quantity=charge.quantity, day=charge.charged_on
        ),
        "amount_minor": charge.amount_minor,
        "basis": {
            "charge_id": str(charge.pk),
            "service": charge.service,
            "charge_kind": charge.kind,
            "quantity": charge.quantity,
            "charged_on": charge.charged_on.isoformat(),
        },
        "charge": charge,
    }


def _extras(client: Client, currency: str) -> list[dict]:
    """The lines any draft in ``currency`` ends with: the open service charges, then the open adjustments (last, where
    ``adjust`` puts a new one)."""
    lines = [_charge_line(charge) for charge in open_charges(client).filter(currency=currency)]
    return lines + [_adjustment_line(adjustment) for adjustment in _open_adjustments(client, currency)]


def _open_adjustments(client: Client, currency: str) -> list[Adjustment]:
    # guard: unscoped-ok: the client's adjustments not yet carried by an issued invoice, read by the service
    rows = Adjustment.objects.filter(client=client, currency=currency).exclude(invoice__status__in=LIVE)
    return list(rows.order_by("created_at", "id"))


def propose(client: Client, period: date) -> Proposal | None:
    """What the month's draft holds now, or None when no contract version was in force in the month."""
    spans = segments(client, period)
    if not spans:
        return None
    newest = spans[-1].version
    currency = newest.currency
    month_days = calendar.monthrange(period.year, period.month)[1]
    report = accepted_report(client, period)
    days = report_days(report) if report is not None else None
    settings_row = finance_settings.current()
    source = settings_row.student_count_source
    count = student_count(client, period, source)
    lines, notes, used_report = [], [], False
    for span in spans:
        version = span.version
        if version.currency != currency:  # two currencies are never added: the older version's days are left out
            notes.append(commission.CURRENCY_DIFFERS)
            continue
        if version.base_fee_minor is not None:
            lines.append(
                {
                    "kind": Kind.BASE_FEE,
                    "description": f"Base fee, {version.plan}, {span.first:%Y-%m-%d} to {span.last:%Y-%m-%d}",
                    "amount_minor": commission.pro_rata(version.base_fee_minor, span.days, month_days),
                    "basis": {"version_id": str(version.pk), "days": span.days, "month_days": month_days},
                }
            )
        terms = terms_of(version)
        counted, uncounted, totals = None, "", None
        if terms is not None and terms.model in (commission.PER_ORDER,):
            totals = orders.current_totals(client.pk, period)
            uncounted = orders.problem_of(totals, closed=True)
            if not uncounted:
                counted = orders.count(totals, span.first, span.last, terms.currency)
        month = commission.Month(
            first=span.first,
            last=span.last,
            month_days=month_days,
            contract_currency=currency,
            days=days,
            student_count=count,
            count_source=source,
            orders=counted,
            orders_problem=uncounted,
        )
        result = commission.compute(terms, month)
        if result.amount_minor is None:
            notes.append(result.reason)
            continue
        basis = {"version_id": str(version.pk), **result.basis}
        if counted is not None:  # the signed totals the orders were checked against, not the monthly report
            basis.update({"sales_totals_id": str(totals.pk), "through_seq": totals.through_seq})
        elif terms.model not in (commission.FLAT,) and report is not None:
            basis.update({"report_id": str(report.pk), "report_version": report.version})
            used_report = True
        lines.append(
            {
                "kind": Kind.COMMISSION,
                "description": f"Commission, {span.first:%Y-%m-%d} to {span.last:%Y-%m-%d}",
                "amount_minor": result.amount_minor,
                "basis": basis,
                "orders": counted.events if counted is not None else (),  # recorded as billed when issued
            }
        )
    lines += _extras(client, currency)
    lines, carried = order_credits.fit(client.pk, currency, period, lines)
    if carried:
        notes.append(order_credits.CARRIED)
    return Proposal(
        version=newest,
        currency=currency,
        first=spans[0].first,
        last=spans[-1].last,
        lines=lines,
        notes=sorted(set(notes)),
        report=report if used_report else None,
    )


def propose_charges(client: Client, period: date, currency: str) -> Proposal | None:
    """What the month's ``charges_only`` draft in ``currency`` holds now (no line, once its charges are reversed or on
    another invoice), or None when no contract version was in force in the month."""
    spans = segments(client, period)
    if not spans:
        return None
    return Proposal(
        version=spans[-1].version,
        currency=currency,
        first=spans[0].first,
        last=spans[-1].last,
        lines=_extras(client, currency),
        notes=[],
        report=None,
        charges_only=True,
    )


def _propose_for(client: Client, invoice: Invoice) -> Proposal | None:
    if invoice.charges_only:
        return propose_charges(client, invoice.period, invoice.currency)
    return propose(client, invoice.period)


def _missing_charge_drafts(client: Client, period: date) -> list[Proposal]:
    """The ``charges_only`` drafts the month still needs: one per currency, other than the contract's, with an open
    charge that no draft carries yet (a charge waiting on an earlier month's draft does not start another every
    month) and no invoice of the month in it."""
    spans = segments(client, period)
    if not spans:
        return []
    # guard: unscoped-ok: which charges a draft already carries, read by the service that bills them
    drafted = InvoiceLine.objects.filter(charge__client=client, invoice__status=Status.DRAFT).values("charge_id")
    waiting = set(open_charges(client).exclude(pk__in=drafted).values_list("currency", flat=True))
    # guard: unscoped-ok: the currencies the client's month is already invoiced in
    held = Invoice.objects.filter(client=client, period=period).exclude(status=Status.VOID)
    waiting -= {spans[-1].version.currency, *held.values_list("currency", flat=True)}
    return [propose_charges(client, period, currency) for currency in sorted(waiting)]


def _adjustment_line(adjustment: Adjustment) -> dict:
    return {
        "kind": Kind.ADJUSTMENT,
        "description": "Adjustment",
        "amount_minor": adjustment.amount_minor,
        "basis": {"adjustment_id": str(adjustment.pk)},
        "adjustment": adjustment,
    }


def _lines_of(invoice: Invoice) -> list[InvoiceLine]:
    # guard: unscoped-ok: the lines of the invoice the service holds locked
    return list(InvoiceLine.objects.filter(invoice=invoice).order_by("position"))


# Where a commission line's numbers were read, not what they are: the signed totals or the report version.
PROVENANCE = frozenset({"sales_totals_id", "through_seq", "report_id", "report_version"})


def _numbers(basis: dict) -> dict:
    return {key: value for key, value in basis.items() if key not in PROVENANCE}


def _same(invoice: Invoice, proposal: Proposal) -> bool:
    """Every line and note as the draft has them. A newer source that says the same is no difference: ``_refresh``."""
    held = [(line.kind, line.amount_minor, _numbers(line.basis)) for line in _lines_of(invoice)]
    wanted = [(line["kind"], line["amount_minor"], _numbers(line["basis"])) for line in proposal.lines]
    return held == wanted and invoice.commission_notes == proposal.notes


def _refresh(invoice: Invoice, proposal: Proposal) -> None:
    """A draft that is the ``_same`` as the proposal names the newest source of its numbers. Nothing a person decides
    on changes, so its version stays."""
    for line, wanted in zip(_lines_of(invoice), proposal.lines, strict=True):
        if line.basis != wanted["basis"]:
            line.basis = wanted["basis"]
            line.save(update_fields=["basis", "updated_at"])
    if invoice.monthly_report != proposal.report:
        invoice.monthly_report = proposal.report
        invoice.save()


def _write_lines(invoice: Invoice, lines: list[dict]) -> None:
    # guard: unscoped-ok: the lines of the locked draft, replaced by the service that builds it
    InvoiceLine.objects.filter(invoice=invoice).delete()
    for position, line in enumerate(lines, 1):
        # guard: unscoped-ok: system write under the invoice lock
        InvoiceLine.objects.create(
            invoice=invoice,
            position=position,
            kind=line["kind"],
            description=line["description"][:200],
            amount_minor=line["amount_minor"],
            basis=line["basis"],
            adjustment=line.get("adjustment"),
            charge=line.get("charge"),
            corrects=line.get("corrects"),
        )
    total = sum(line["amount_minor"] for line in lines)
    invoice.subtotal_minor = total
    invoice.total_minor = total  # no tax line (§11.3)


def _apply(invoice: Invoice, proposal: Proposal) -> None:
    invoice.contract_version = proposal.version
    invoice.currency = proposal.currency
    invoice.charges_only = proposal.charges_only
    invoice.period_start = proposal.first
    invoice.period_end = proposal.last
    invoice.monthly_report = proposal.report
    invoice.commission_notes = proposal.notes
    invoice.newer_data = False
    invoice.built_at = timezone.now()


def _lock_client(pk) -> Client:
    # guard: unscoped-ok: the client the caller named, locked (step 2b); finance.manage or the beat (scope all)
    client = Client.objects.select_for_update(no_key=True).filter(pk=pk).first()
    if client is None:
        raise NotFound("This client does not exist.", "not_found")
    return client


def _held(client: Client, period: date) -> Invoice | None:
    """The month's contract invoice that is not void (its ``charges_only`` ones are apart)."""
    # guard: unscoped-ok: the client's invoice of the month that is not void, locked after the client
    rows = Invoice.objects.select_for_update().filter(client=client, period=period, charges_only=False)
    return rows.exclude(status=Status.VOID).first()


def _held_charges(client: Client, period: date) -> list[Invoice]:
    # guard: unscoped-ok: the client's charges_only invoices of the month that are not void, locked after the client
    rows = Invoice.objects.select_for_update().filter(client=client, period=period, charges_only=True)
    return list(rows.exclude(status=Status.VOID).order_by("id"))


def _in_the_way(client: Client, period: date, proposal: Proposal) -> Invoice | None:
    """A ``charges_only`` invoice of the month in the currency the contract invoice would now have: only when the
    contract's currency changed after that invoice was made. One of the two must be voided first."""
    return next((row for row in _held_charges(client, period) if row.currency == proposal.currency), None)


def _refuse_if_in_the_way(client: Client, period: date, proposal: Proposal) -> None:
    other = _in_the_way(client, period, proposal)
    if other is not None:
        error = Conflict(
            "This month has an invoice of service charges in the contract's new currency: issue and void it first.",
            "currency_invoice_exists",
        )
        error.extra = {"invoice": str(other.pk)}
        raise error


def _drafted(actor, request, invoice: Invoice, *, rebuilt: bool) -> None:
    audit.record(
        "finance.invoice_drafted",
        actor=actor,
        target_type="invoice",
        target_id=invoice.pk,
        request=request,
        details={
            "invoice_id": str(invoice.pk),
            "client_id": str(invoice.client_id),
            "period": f"{invoice.period:%Y-%m}",
            "rebuilt": rebuilt,
            "commission_line": any(line.kind == Kind.COMMISSION for line in _lines_of(invoice)),
            "commission_notes": list(invoice.commission_notes),
        },
    )


def _create(client: Client, period: date, proposal: Proposal) -> Invoice:
    invoice = Invoice(client=client, period=period, subtotal_minor=0, total_minor=0)
    _apply(invoice, proposal)
    try:
        with transaction.atomic():  # a savepoint: a draft made meanwhile is a 409
            invoice.save()
    except IntegrityError:
        raise Conflict("This month already has an invoice.", "invoice_exists") from None
    _write_lines(invoice, proposal.lines)
    invoice.save()
    return invoice


def _rebuild(invoice: Invoice, proposal: Proposal) -> None:
    _apply(invoice, proposal)
    invoice.save()  # its currency first: a trigger compares each charge line with it
    _write_lines(invoice, proposal.lines)
    invoice.version += 1
    invoice.save()


def _mark_newer(invoice: Invoice) -> None:
    if not invoice.newer_data:
        invoice.newer_data = True
        invoice.version += 1
        invoice.save()


def _settle(client: Client, period: date, held: Invoice | None, proposal: Proposal | None) -> str:
    """The beat's step for one invoice of the month: what the draft held (or none) becomes."""
    if held is not None and held.status != Status.DRAFT:
        return "issued"
    if proposal is None:
        return "none"
    blocked = not proposal.charges_only and _in_the_way(client, period, proposal) is not None
    if held is None:
        if blocked:
            return "blocked"
        invoice = _create(client, period, proposal)
        _drafted(audit.SYSTEM, None, invoice, rebuilt=False)
        return "created"
    if _same(held, proposal):
        _refresh(held, proposal)
        return "unchanged"
    if held.edited_at is not None or blocked:
        _mark_newer(held)
        return "marked"
    _rebuild(held, proposal)
    _drafted(audit.SYSTEM, None, held, rebuilt=True)
    return "rebuilt"


def build_for_system(client_id, period: date) -> list[str]:
    """The beat's step for one client, an outcome per invoice of the month: the contract invoice's first, then its
    ``charges_only`` ones'. ``created``, ``rebuilt``, ``marked`` (an adjusted draft that would change), ``unchanged``,
    ``issued`` (left alone), ``none`` (no contract version in the month) or ``blocked`` (``_in_the_way``)."""
    with transaction.atomic(), audit.batch():
        client = _lock_client(client_id)
        proposal = propose(client, period)
        outcomes = [_settle(client, period, _held(client, period), proposal)]
        for held in _held_charges(client, period):
            outcomes.append(_settle(client, period, held, _propose_for(client, held)))
        for missing in _missing_charge_drafts(client, period):
            outcomes.append(_settle(client, period, None, missing))
        return outcomes


def generate_drafts(period: date | None = None) -> dict[str, int]:
    """Beat, on the 3rd (Cairo): the month that just closed, for every client that owes a report for it (a contract
    version in force in the month, not archived). Idempotent: a second run changes nothing."""
    period = period or monthly.previous_month(monthly.month_start(cairo_today()))
    counts: dict[str, int] = {}
    for client in monthly.expected_clients(period):
        for outcome in build_for_system(client.pk, period):
            counts[outcome] = counts.get(outcome, 0) + 1
    return counts


# --- the permission, before anything else ---------------------------------------------------------------------------
# A write view calls these before it validates the request or looks an invoice up, so a caller without
# finance.manage gets 403 (audited as refused), never a 400 or a 404. The service checks again under its locks.


def _require(permissions: dict) -> None:
    if MANAGE not in permissions:
        raise Forbidden(f"You need the {MANAGE} permission.", "permission_denied")


BUSINESS = "clients.business_metrics"


def _require_sales_if_commission(permissions: dict, invoice: Invoice) -> None:
    """Issuing or crediting an invoice that carries a commission line compares against its total, which is hidden
    without ``clients.business_metrics`` (it reveals the commission, so the client's sales). Checked before any such
    comparison: otherwise the refusals (``credit_exceeds_total``, ``negative_total``) would let the total be probed."""
    if BUSINESS not in permissions and any(line.kind in SALES_LINES for line in _lines_of(invoice)):
        raise Forbidden(
            f"This invoice carries a commission line: you also need the {BUSINESS} permission.",
            "business_numbers_hidden",
        )


def _gate(actor) -> None:
    _require(rbac.effective_permissions(actor))


@audit.refusals("finance.invoice_drafted", target_type="invoice")
def may_build(actor, *, request=None) -> None:
    _gate(actor)


@audit.refusals("finance.adjustment_added", target_type="invoice")
def may_adjust(actor, *, request=None) -> None:
    _gate(actor)


@audit.refusals("finance.invoice_issued", target_type="invoice")
def may_issue(actor, *, request=None) -> None:
    _gate(actor)


@audit.refusals("finance.invoice_voided", target_type="invoice")
def may_void(actor, *, request=None) -> None:
    _gate(actor)


@audit.refusals("finance.credit_note_issued", target_type="invoice")
def may_credit(actor, *, request=None) -> None:
    _gate(actor)


# --- shared steps of a person's write -------------------------------------------------------------------------------


def _step_up(actor, request) -> None:
    rbac.require_session(actor, request)
    accounts.require_step_up(getattr(request, "staff_session", None), PURPOSE)


def _check_version(seen: int | None, current: int) -> None:
    if seen is None:
        raise VersionRequired("Name the version this change was made on.", "version_required")
    if seen != current:
        raise StaleVersion()


def _locked_invoice(invoice_id) -> tuple[Client, Invoice]:
    # guard: unscoped-ok: the invoice the caller named; the caller holds finance.manage (scope all)
    client_id = Invoice.objects.filter(pk=invoice_id).values_list("client_id", flat=True).first()
    if client_id is None:
        raise NotFound("This invoice does not exist.", "not_found")
    client = _lock_client(client_id)
    # guard: unscoped-ok: the invoice named, locked after its client
    return client, Invoice.objects.select_for_update().get(pk=invoice_id)


def _reason(value) -> str:
    text = (value or "").strip()
    if not text:
        raise Invalid("Give the reason.", "reason_required")
    if len(text) > REASON_MAX:
        raise Invalid(f"At most {REASON_MAX} characters.", "too_long")
    return text


def _amount(value, *, signed: bool) -> int:
    if type(value) is not int or value == 0 or abs(value) > MAX_MINOR or (not signed and value < 0):
        raise Invalid("Give the amount as a whole number of minor units, not zero.", "invalid_amount")
    return value


# --- build or rebuild a draft (a person) ----------------------------------------------------------------------------


@audit.refusals("finance.invoice_drafted", target_type="invoice")
def build_draft(actor, *, client_id, period: date, request=None) -> Invoice:
    """The month's draft for a client, built now, with a draft for each other currency its open service charges are in
    (§4.6). Returned: the contract invoice's draft, or, when the month already has that invoice, the first
    ``charges_only`` draft built. A month that already has every invoice it needs: 409 (``draft_exists``, rebuild it
    instead; ``already_issued``)."""
    if not isinstance(period, date) or period.day != 1:
        raise Invalid("Give a month.", "invalid_period")
    if period >= monthly.month_start(cairo_today()):
        raise Invalid("Only a closed month is invoiced.", "period_open")
    with transaction.atomic(), audit.batch():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions)
        client = _lock_client(client_id)
        held = _held(client, period)
        missing = _missing_charge_drafts(client, period)
        if held is not None and not missing:
            code = "draft_exists" if held.status == Status.DRAFT else "already_issued"
            error = Conflict("This month already has an invoice.", code)
            error.extra = {"invoice": str(held.pk)}
            raise error
        if held is None:
            proposal = propose(client, period)
            if proposal is None:
                raise Conflict("No contract version was in force in this month.", "no_contract")
            _refuse_if_in_the_way(client, period, proposal)
            missing.insert(0, proposal)
        _step_up(actor, request)
        built = []
        for proposal in missing:
            invoice = _create(client, period, proposal)
            _drafted(actor, request, invoice, rebuilt=False)
            built.append(invoice)
    return built[0]


@audit.refusals("finance.invoice_drafted", target_type="invoice")
def rebuild_draft(actor, invoice_id, *, version: int | None, request=None) -> Invoice:
    """Rebuilds a draft from the newest data, on purpose (an adjusted one too: its adjustments are open, so they come
    back as lines). An issued invoice is never rebuilt (409 ``not_a_draft``)."""
    with transaction.atomic(), audit.batch():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions)
        client, invoice = _locked_invoice(invoice_id)
        _check_version(version, invoice.version)
        if invoice.status != Status.DRAFT:
            raise Conflict("Only a draft is rebuilt.", "not_a_draft")
        proposal = _propose_for(client, invoice)
        if proposal is None:
            raise Conflict("No contract version was in force in this month.", "no_contract")
        if not invoice.charges_only:
            _refuse_if_in_the_way(client, invoice.period, proposal)
        _step_up(actor, request)
        _rebuild(invoice, proposal)
        _drafted(actor, request, invoice, rebuilt=True)
    return invoice


# --- adjustments ----------------------------------------------------------------------------------------------------


@audit.refusals("finance.adjustment_added", target_type="invoice")
def adjust(
    actor, invoice_id, *, amount_minor, reason: str, version: int | None, service: str = Service.LMS, request=None
) -> Invoice:
    """Adds a signed amount, with a reason, to a draft (design/finance.md §4.1): stored as an open adjustment of the
    client, so a rebuild keeps it. The draft counts as edited: the beat no longer rebuilds it. ``service``: which of
    the company's services it corrects; fixed with the adjustment, and never written on the invoice."""
    amount = _amount(amount_minor, signed=True)
    if service not in Service.values:
        raise Invalid("Choose a known service.", "invalid_service")
    reason = _reason(reason)
    with transaction.atomic(), audit.batch():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions)
        client, invoice = _locked_invoice(invoice_id)
        _check_version(version, invoice.version)
        if invoice.status != Status.DRAFT:
            raise Conflict("Only a draft takes an adjustment.", "not_a_draft")
        _step_up(actor, request)
        # guard: unscoped-ok: system write under the client and invoice locks
        adjustment = Adjustment.objects.create(
            client=client,
            amount_minor=amount,
            currency=invoice.currency,
            reason=reason,
            service=service,
            created_by=actor,
        )
        kept = [line for line in _lines_of(invoice) if line.kind not in (Kind.ORDER_CREDIT,)]
        lines = [_as_dict(line) for line in kept] + [_adjustment_line(adjustment)]
        if not invoice.charges_only:  # the adjustment changes how much of an order credit fits
            lines, carried = order_credits.fit(client.pk, invoice.currency, invoice.period, lines)
            notes = set(invoice.commission_notes) - {order_credits.CARRIED}
            invoice.commission_notes = sorted(notes | ({order_credits.CARRIED} if carried else set()))
        _write_lines(invoice, lines)
        invoice.edited_by = actor
        invoice.edited_at = timezone.now()
        invoice.version += 1
        invoice.save()
        audit.record(
            "finance.adjustment_added",
            actor=actor,
            target_type="invoice",
            target_id=invoice.pk,
            request=request,
            details={
                "adjustment_id": str(adjustment.pk),
                "client_id": str(client.pk),
                "invoice_id": str(invoice.pk),
                "service": adjustment.service,
            },
        )
    return invoice


def _as_dict(line: InvoiceLine) -> dict:
    return {
        "kind": line.kind,
        "description": line.description,
        "amount_minor": line.amount_minor,
        "basis": line.basis,
        "adjustment": line.adjustment,
        "charge": line.charge,
    }


# --- numbers and snapshots ------------------------------------------------------------------------------------------


def next_number(series: str, year: int) -> str:
    """The next number of a gapless series in a year, e.g. ``INV-2027-0001``. The counter row is locked until the
    caller's transaction ends: a rolled-back issue gives its number back."""
    try:
        with transaction.atomic():  # a savepoint: the year's first number, made once
            DocumentCounter.objects.get_or_create(series=series, year=year)  # guard: unscoped-ok: system counter
    except IntegrityError:
        pass
    # guard: unscoped-ok: the series' counter, locked in the issuing transaction
    counter = DocumentCounter.objects.select_for_update().get(series=series, year=year)
    counter.last += 1
    counter.save(update_fields=["last"])
    return f"{series}-{year}-{counter.last:04d}"


def canonical(document: dict) -> str:
    """One text per document: sorted keys, no spaces, ASCII only."""
    return json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def sha256_hex(text: str) -> str:
    return hashlib.sha256(text.encode("ascii")).hexdigest()


def _salt() -> str:
    """32 random bytes, so the audited hash of a small invoice cannot be searched back to its amount (§4.3)."""
    return secrets.token_bytes(SALT_BYTES).hex()


def _client_part(client: Client) -> dict:
    return {"id": str(client.pk), "name": client.name, "slug": client.slug}


def _seller_part(settings_now) -> dict:
    """The seller's texts of an issued document, an invoice or a credit note: the Settings' company name and footer of
    now. A text that is not set has no key."""
    footer, seller = settings_now.invoice_footer, settings_now.company_name
    return {**({"footer": footer} if footer else {}), **({"seller": {"name": seller}} if seller else {})}


def _require_seller(settings_now) -> None:
    """No invoice and no credit note is issued without the seller's name: it is copied into the document for good."""
    if not settings_now.company_name:
        raise Conflict("Set the company name in the finance settings first.", "company_name_missing")


def _snapshot(invoice: Invoice, client: Client, lines: list[InvoiceLine], settings_now) -> dict:
    version = invoice.contract_version
    report = invoice.monthly_report
    return {
        "schema": INVOICE_SCHEMA,
        "number": invoice.number,
        "issued_on": invoice.issued_on.isoformat(),
        "due_on": invoice.due_on.isoformat(),
        "payment_terms_days": invoice.payment_terms_days,
        "client": _client_part(client),
        "contract": {"id": str(version.contract_id), "version_id": str(version.pk), "version": version.version},
        "period": f"{invoice.period:%Y-%m}",
        "period_start": invoice.period_start.isoformat(),
        "period_end": invoice.period_end.isoformat(),
        "currency": invoice.currency,
        "exponent": exponent(invoice.currency),
        "lines": [
            {"kind": line.kind, "description": line.description, "amount_minor": line.amount_minor, "basis": line.basis}
            for line in lines
        ],
        "subtotal_minor": invoice.subtotal_minor,
        "total_minor": invoice.total_minor,
        "report": (
            {"id": str(report.pk), "version": report.version, "payload_sha256": report.payload_sha256}
            if report is not None
            else None
        ),
        **_seller_part(settings_now),
        "salt": _salt(),
    }


def footer_of(document: Invoice | CreditNote) -> str | None:
    """The footer the document was issued with, from its snapshot only. ``None`` for a draft, for a document issued with
    no footer and for one issued before the snapshot held it: never the Settings' text of today."""
    return (json.loads(document.snapshot).get("footer") or None) if document.snapshot else None


def seller_of(document: Invoice | CreditNote) -> str | None:
    """The company name the document was issued with, from its snapshot only. ``None`` for a draft, and for a document
    issued while no name was set or before the snapshot held it."""
    return ((json.loads(document.snapshot).get("seller") or {}).get("name") or None) if document.snapshot else None


# --- issue ----------------------------------------------------------------------------------------------------------


def _payment_terms(invoice: Invoice, settings_now) -> int:
    """The contract version's payment terms, else the Settings' value now (copied onto the invoice)."""
    days = invoice.contract_version.payment_terms_days
    return days if days is not None else settings_now.payment_terms_days


@audit.refusals("finance.invoice_issued", target_type="invoice")
def issue(
    actor, invoice_id, *, version: int | None, confirm_missing_commission: tuple[str, ...] = (), request=None
) -> Invoice:
    """Issues a draft: its number, due date and snapshot. Never by the beat.

    **Only an up-to-date draft** (design/finance.md §4.3): its lines are worked out again first, and when they differ
    nothing is issued: the draft is marked ``newer_data`` and the answer is 409 ``stale_draft``, so that a person
    rebuilds it and looks again. **Revenue share is never left out in silence**: when the contract has commission terms
    and the draft gives a reason (``commission.TO_CONFIRM``) for which some of it is missing, it is issued only when
    ``confirm_missing_commission`` names every such reason; else 409 with the first one not named. Without a company
    name in the Settings nothing is issued (409 ``company_name_missing``)."""
    if not issuing_enabled():
        raise AuditedConflict("Issuing invoices is switched off on this panel.", "issuing_disabled")
    with transaction.atomic(), audit.batch():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions)
        client, invoice = _locked_invoice(invoice_id)
        _require_sales_if_commission(permissions, invoice)
        _check_version(version, invoice.version)
        if invoice.status != Status.DRAFT:
            raise Conflict("This invoice has been issued already.", "not_a_draft")
        proposal = _propose_for(client, invoice)
        stale = proposal is None or not _up_to_date(invoice, proposal)
        if stale:
            _mark_newer(invoice)  # kept: the refusal is raised after this transaction
        else:
            _refresh(invoice, proposal)
            _issue(actor, client, invoice, proposal, confirm_missing_commission, request)
    if stale:
        raise Conflict(
            "This draft is out of date: rebuild it, look at it again, then issue it.",
            "stale_draft",
        )
    return invoice


def _up_to_date(invoice: Invoice, proposal: Proposal) -> bool:
    """What the beat calls ``unchanged``, in the currency the invoice would have now."""
    return invoice.currency == proposal.currency and _same(invoice, proposal)


def _issue(actor, client: Client, invoice: Invoice, proposal: Proposal, confirmed: tuple[str, ...], request) -> None:
    missing = [code for code in invoice.commission_notes if code in commission.TO_CONFIRM]
    unnamed = [code for code in missing if code not in confirmed]
    if unnamed:
        error = Conflict(
            "Revenue share is missing from this draft. Name each reason to issue it without: "
            + "; ".join(commission.REASONS[code] for code in missing)
            + ".",
            unnamed[0],
        )
        error.extra = {"missing_commission": missing}
        raise error
    lines = _lines_of(invoice)
    if not lines:
        raise Conflict("This draft has no line.", "empty_invoice")
    if invoice.total_minor < 0:
        raise Conflict("The total is below zero: change the adjustments first.", "negative_total")
    carried = [line.adjustment_id for line in lines if line.adjustment_id is not None]
    # guard: unscoped-ok: the draft's adjustments, locked so two drafts cannot both carry one
    held = list(Adjustment.objects.select_for_update(of=("self",)).filter(pk__in=carried).select_related("invoice"))
    if any(row.invoice is not None and row.invoice.status != Status.VOID for row in held):
        raise Conflict("An adjustment of this draft is on another invoice now: rebuild the draft.", "stale_draft")
    # a charge is billed and reversed only under its client's lock, held here (a trigger checks both again)
    charged = {line.charge_id for line in lines if line.charge_id is not None}
    if charged and open_charges(client).filter(pk__in=charged).count() != len(charged):
        raise Conflict(
            "A service charge of this draft was reversed or is on another invoice now: rebuild the draft.",
            "stale_draft",
        )
    settings_now = finance_settings.current()  # read once: the terms, the footer and the name are of one moment
    _require_seller(settings_now)
    _step_up(actor, request)
    today = cairo_today()
    invoice.number = next_number(DocumentCounter.Series.INVOICE, today.year)
    invoice.issued_on = today
    invoice.payment_terms_days = _payment_terms(invoice, settings_now)
    invoice.due_on = today + timedelta(days=invoice.payment_terms_days)
    invoice.issued_by = actor
    invoice.issued_at = timezone.now()
    invoice.snapshot = canonical(_snapshot(invoice, client, lines, settings_now))
    invoice.snapshot_sha256 = sha256_hex(invoice.snapshot)
    invoice.status = Status.ISSUED
    invoice.newer_data = False
    invoice.version += 1
    invoice.save()
    for row in held:
        row.invoice = invoice
        row.save(update_fields=["invoice", "updated_at"])
    # the orders each commission line counted; the draft is up to date, so the proposal's lines are its own
    billed = [
        BilledOrder(line=line, event_id=event_id)
        for line, proposed in zip(lines, proposal.lines, strict=True)
        for event_id in proposed.get("orders", ())
    ]
    # guard: unscoped-ok: system write under the client and invoice locks
    BilledOrder.objects.bulk_create(billed, batch_size=1000)
    report = invoice.monthly_report
    audit.record(
        "finance.invoice_issued",
        actor=actor,
        target_type="invoice",
        target_id=invoice.pk,
        request=request,
        details={
            "invoice_id": str(invoice.pk),
            "client_id": str(client.pk),
            "number": invoice.number,
            "period": f"{invoice.period:%Y-%m}",
            "snapshot_sha256": invoice.snapshot_sha256,
            "report_id": str(report.pk) if report is not None else None,
            "report_version": report.version if report is not None else None,
            **({"confirmed_missing": missing} if missing else {}),
        },
    )


# --- void and credit notes ------------------------------------------------------------------------------------------


@audit.refusals("finance.invoice_voided", target_type="invoice")
def void(actor, invoice_id, *, reason: str, reason_code: str, version: int | None, request=None) -> Invoice:
    """Voids an issued or overdue invoice: it keeps its number, shown as void, never reused. An invoice with a credit
    note is not voided (409 ``has_credit_notes``), nor one a payment is allocated to (409 ``has_payments``): a paid
    invoice takes a credit note, or the allocation is cancelled first."""
    reason = _reason(reason)
    if reason_code not in Invoice.VoidReason.values:
        raise Invalid("Choose a known reason.", "invalid_reason_code")
    with transaction.atomic(), audit.batch():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions)
        client, invoice = _locked_invoice(invoice_id)
        _check_version(version, invoice.version)
        if invoice.status == Status.VOID:
            raise Conflict("This invoice is void already.", "already_void")
        if invoice.status not in LIVE:
            raise Conflict("Only an issued invoice is voided; a draft is rebuilt.", "not_issued")
        # guard: unscoped-ok: whether the locked invoice has a credit note
        if CreditNote.objects.filter(invoice=invoice).exists():
            raise Conflict("This invoice has a credit note: credit the rest instead.", "has_credit_notes")
        if settlement.of(invoice).paid_minor:
            raise Conflict(
                "A payment is linked to this invoice: write a credit note, or cancel the link first.", "has_payments"
            )
        if order_credits.given_back(invoice):
            raise Conflict(
                "A later invoice credits reversed orders of this one: credit the rest, or void that one first.",
                "orders_credited",
            )
        _step_up(actor, request)
        invoice.status = Status.VOID
        invoice.voided_by = actor
        invoice.voided_at = timezone.now()
        invoice.void_reason = reason
        invoice.void_reason_code = reason_code
        invoice.version += 1
        invoice.save()
        overdue.clear(invoice)  # the warning and the proposal resolve with the void (design/finance.md §5)
        from . import corrections  # here: corrections imports this module

        corrections.clear(invoice)  # nothing is left to correct on a void invoice (§2.4)
        audit.record(
            "finance.invoice_voided",
            actor=actor,
            target_type="invoice",
            target_id=invoice.pk,
            request=request,
            details={
                "invoice_id": str(invoice.pk),
                "client_id": str(client.pk),
                "number": invoice.number,
                "reason_kind": reason_code,
            },
        )
    return invoice


def credited(invoice: Invoice) -> int:
    # guard: unscoped-ok: the sum of an invoice's credit notes, for a reader the caller checked
    return sum(CreditNote.objects.filter(invoice=invoice).values_list("amount_minor", flat=True))


@audit.refusals("finance.credit_note_issued", target_type="invoice")
def credit(
    actor,
    invoice_id,
    *,
    amount_minor,
    reason: str,
    version: int | None,
    for_reversed_orders: bool | None = None,
    request=None,
) -> CreditNote:
    """Issues a credit note against an issued invoice (the only way to reduce one): its own gapless number, a reason
    and a salted snapshot. The invoice's credit notes never add up to more than its total (409
    ``credit_exceeds_total``, checked under the invoice's lock).

    While the invoice has an **open order credit** (design/finance.md §3.6) the caller says whether the note is for the
    reversed orders (409 ``order_credit_open`` otherwise): ``True`` takes at most what is open and settles that much of
    it; ``False`` is about something else and leaves it open.

    The snapshot holds the Settings' company name and footer of now, as an invoice's does; without a company name
    nothing is issued (409 ``company_name_missing``)."""
    amount = _amount(amount_minor, signed=False)
    reason = _reason(reason)
    if not issuing_enabled():
        raise AuditedConflict("Issuing invoices is switched off on this panel.", "issuing_disabled")
    with transaction.atomic(), audit.batch():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions)
        client, invoice = _locked_invoice(invoice_id)
        _require_sales_if_commission(permissions, invoice)
        _check_version(version, invoice.version)
        if invoice.status not in LIVE:
            raise Conflict("Only an issued invoice takes a credit note.", "not_issued")
        open_minor = order_credits.open_on(invoice)
        if open_minor and for_reversed_orders is None:
            error = Conflict(
                "This invoice has an open credit for reversed orders: say whether this note is for them.",
                "order_credit_open",
            )
            error.extra = {"open_minor": open_minor}
            raise error
        if for_reversed_orders and not open_minor:
            raise Invalid("This invoice has no open credit for reversed orders.", "no_order_credit")
        if for_reversed_orders and amount > open_minor:
            error = Conflict(
                "This is more than the open credit for reversed orders: write another note for the rest.",
                "credit_exceeds_order_credit",
            )
            error.extra = {"open_minor": open_minor}
            raise error
        said = for_reversed_orders if open_minor else None
        # what later invoices gave back for its orders is no longer there to credit
        if credited(invoice) + amount > invoice.total_minor or amount > order_credits.creditable(invoice):
            raise Conflict("The credit notes would exceed the invoice's total.", "credit_exceeds_total")
        settings_now = finance_settings.current()
        _require_seller(settings_now)
        _step_up(actor, request)
        today = cairo_today()
        number = next_number(DocumentCounter.Series.CREDIT_NOTE, today.year)
        snapshot = canonical(
            {
                "schema": CREDIT_NOTE_SCHEMA,
                "number": number,
                "issued_on": today.isoformat(),
                "invoice": {"id": str(invoice.pk), "number": invoice.number},
                "client": _client_part(client),
                "currency": invoice.currency,
                "exponent": exponent(invoice.currency),
                "amount_minor": amount,
                "reason": reason,
                **({"for_reversed_orders": said} if said is not None else {}),
                **_seller_part(settings_now),
                "salt": _salt(),
            }
        )
        # guard: unscoped-ok: system write under the client and invoice locks
        note = CreditNote.objects.create(
            invoice=invoice,
            number=number,
            issued_on=today,
            amount_minor=amount,
            currency=invoice.currency,
            reason=reason,
            for_reversed_orders=said,
            snapshot=snapshot,
            snapshot_sha256=sha256_hex(snapshot),
            issued_by=actor,
        )
        invoice.version += 1
        invoice.save()
        if settlement.is_settled(invoice):  # nothing is owed any more: the warning and the proposal resolve
            overdue.clear(invoice)
        audit.record(
            "finance.credit_note_issued",
            actor=actor,
            target_type="invoice",
            target_id=invoice.pk,
            request=request,
            details={
                "credit_note_id": str(note.pk),
                "number": number,
                "invoice_id": str(invoice.pk),
                "invoice_number": invoice.number,
                "snapshot_sha256": note.snapshot_sha256,
            },
        )
    return note


# --- overdue --------------------------------------------------------------------------------------------------------


def days_overdue(invoice: Invoice, today: date | None = None) -> int:
    """Days since ``due_on`` for an issued or overdue invoice (overdue from the day after it, §4.5) with something
    still to pay; else 0. Reads no more when the row comes from ``settlement.with_settlement``."""
    if invoice.status not in LIVE or invoice.due_on is None:
        return 0
    days = max(0, ((today or cairo_today()) - invoice.due_on).days)
    if not days:
        return 0
    held = settlement.read(invoice) if hasattr(invoice, "open_sum") else settlement.of(invoice)
    return days if held.open_minor else 0


def sweep_overdue(today: date | None = None) -> int:
    """Daily: every issued invoice with something to pay whose due date has passed becomes ``overdue`` (the count
    returned). Then, for every such overdue invoice, the day-1 warning and, from
    ``FinanceSettings.overdue_proposal_days`` (read now), the suspension proposal (``finance.overdue.raise_alerts``):
    each opened once per invoice, never an amount."""
    today = today or cairo_today()
    proposal_days = finance_settings.current().overdue_proposal_days
    moved = 0
    # guard: unscoped-ok: system sweep by the beat; nothing is shown
    late = settlement.owing(Invoice.objects.filter(status__in=LIVE, due_on__lt=today))
    due = list(late.values_list("pk", flat=True))
    for pk in due:
        with transaction.atomic(), audit.batch():
            # guard: unscoped-ok: the invoice the sweep found, locked
            invoice = Invoice.objects.select_for_update().filter(pk=pk, status__in=LIVE).first()
            if invoice is None or settlement.is_settled(invoice):  # voided, credited or paid meanwhile
                continue
            if invoice.status == Status.ISSUED:
                invoice.status = Status.OVERDUE
                invoice.version += 1
                invoice.save()
                audit.record(
                    "finance.invoice_overdue",
                    actor=audit.SYSTEM,
                    target_type="invoice",
                    target_id=invoice.pk,
                    details={
                        "invoice_id": str(invoice.pk),
                        "client_id": str(invoice.client_id),
                        "number": invoice.number,
                    },
                )
                moved += 1
            overdue.raise_alerts(invoice, today=today, proposal_days=proposal_days)
    return moved


# --- checking the issued snapshots again (manage.py finance_verify_invoices) ----------------------------------------


@dataclass(frozen=True)
class Verified:
    checked: int
    failures: list[str]  # "<kind> <number>: <problem>"


def verify_issued() -> Verified:
    """Every issued invoice and credit note: the snapshot's SHA-256 against the row, and the issuing event in the
    hash-chained audit log with the same hash. Prints numbers and problems only, never an amount."""
    failures, checked = [], 0
    # guard: unscoped-ok: the host command reads every issued invoice; it prints numbers and problems only
    for row in Invoice.objects.exclude(status=Status.DRAFT).order_by("issued_at", "id").iterator():
        checked += 1
        if sha256_hex(row.snapshot) not in (row.snapshot_sha256,):
            failures.append(f"invoice {row.number}: the snapshot does not match its SHA-256")
        elif not audit.recorded("finance.invoice_issued", invoice_id=row.pk, snapshot_sha256=row.snapshot_sha256):
            failures.append(f"invoice {row.number}: no matching finance.invoice_issued event in the audit log")
    # guard: unscoped-ok: the host command reads every credit note; it prints numbers and problems only
    for note in CreditNote.objects.order_by("created_at", "id").iterator():
        checked += 1
        if sha256_hex(note.snapshot) not in (note.snapshot_sha256,):
            failures.append(f"credit note {note.number}: the snapshot does not match its SHA-256")
        elif not audit.recorded(
            "finance.credit_note_issued", credit_note_id=note.pk, snapshot_sha256=note.snapshot_sha256
        ):
            failures.append(f"credit note {note.number}: no matching finance.credit_note_issued event in the audit log")
    return Verified(checked, failures)
