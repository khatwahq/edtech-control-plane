"""Service charges: the price of something extra a client bought from a service, billed on its next invoice
(design/finance.md §4.6). Nothing is charged automatically: a charge is a line on a draft a person reviews and issues.

- **record**: called by the app that approved the purchase (see ``record``'s contract). Append-only; the same
  ``source`` and ``source_ref`` give one charge, however often it is recorded.
- **billing** is ``finance.invoices``' work: every draft built or rebuilt takes the client's open charges, in the
  contract's currency on the contract invoice, in any other currency on a second invoice of the month. Voiding an
  invoice opens its charges again.
- **reverse** (``finance.manage``, step-up ``finance.invoice``, a reason): once, and only while no issued invoice
  carries it (409 ``charge_invoiced``: void that invoice or issue a credit note). A draft that carries it is marked
  ``newer_data`` and is not issued before it is rebuilt.
- **states**: ``pending`` (open; ``waiting_for`` says ``contract`` when no coming invoice can carry it yet),
  ``invoiced`` and ``reversed``.
- **waiting for a contract** (``watch``): one alert per client, ``finance.charge_waiting``, for ``finance.view`` holders
  and Owners, while some charge is ``waiting_for: contract``. Checked when a charge is recorded or reversed, when the
  client's contract is made, changed or ended, and daily (``sweep_waiting``: a contract that starts or ends by date, a
  voided invoice). It names the client, never an amount or what was bought.

Audit events hold ids and codes: never an amount, a quantity, the source's reference or the reason.

Lock order (DEVELOPMENT.md, "Lock order"): the actor (step 1), the ``Client`` row (step 2b), the drafts, then the
session (step 3), the step-up, the writes and the audit event (last). A charge is recorded, billed and reversed only
under its client's lock.
"""

from __future__ import annotations

import re
from datetime import date

from django.db import transaction

from audit import services as audit
from fleet.models import Client
from notifications import services as alerts
from notifications.models import Alert, Severity, Subject
from rbac import services as rbac

from . import invoices, monthly, overdue
from .exceptions import Conflict, Invalid, NotFound
from .models import CURRENCY, VIEW, Invoice, InvoiceLine, ServiceCharge, ServiceChargeReversal
from .serializers import MAX_MINOR
from .server_costs import cairo_today, exponent

MAX_QUANTITY = 2_000_000_000  # fits the column; a bound, never a price
SOURCE = re.compile(r"[a-z][a-z0-9_.]{0,39}")
SOURCE_REF = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,99}")
PENDING, INVOICED, REVERSED = "pending", "invoiced", "reversed"
CONTRACT = "contract"
WAITING_KIND = "finance.charge_waiting"


def _whole(value, limit: int, code: str) -> int:
    if type(value) is not int or not 0 < value <= limit:
        raise Invalid("Give a whole number above zero.", code)
    return value


def record(
    actor,
    *,
    client: Client,
    service: str,
    kind: str,
    quantity: int,
    amount_minor: int,
    currency: str,
    source: str,
    source_ref: str,
    request=None,
) -> tuple[ServiceCharge, bool]:
    """Records what ``client`` owes for something another app has just approved. Returns ``(charge, created)``.

    **This checks no permission and takes no step-up.** Before calling it, the caller must have, in the same database
    transaction as its own approval (so that both are kept or neither):

    1. locked the actor (``rbac.lock_actor``) and checked, on the permissions that returned, its own permission for
       approving this purchase;
    2. checked the actor's live session (``rbac.require_session``) and spent a fresh step-up of its own purpose;
    3. checked that the person may act for this ``client`` and that the client is the one that asked;
    4. taken ``amount_minor`` and ``currency`` from its own stored price (what the person saw and approved), never
       from the request's body.

    This locks the ``Client`` row (step 2b): the caller takes no lock of step 1 or 2 after it, and wraps its
    transaction in ``audit.batch()`` so that the audit head stays the last lock. ``actor`` is a staff user, never the
    system: nothing is charged automatically.

    ``source`` is a fixed name of the caller's (``aireviewer.minutes_request``) and ``source_ref`` the id of the thing
    approved: ids only, never free text. Recording the same pair again changes nothing and returns the **first**
    charge as it was recorded (``created`` False), even if the price has changed since or it was reversed: a new
    purchase needs a new reference. The same pair for another client, service or kind is a mistake of the caller: 409
    ``source_ref_taken``."""
    if service not in ServiceCharge.Service.values:
        raise Invalid("Choose a known service.", "invalid_service")
    if kind not in ServiceCharge.Kind.values:
        raise Invalid("Choose a known kind of charge.", "invalid_kind")
    quantity = _whole(quantity, MAX_QUANTITY, "invalid_quantity")
    amount_minor = _whole(amount_minor, MAX_MINOR, "invalid_amount")
    if not isinstance(currency, str) or not re.fullmatch(CURRENCY, currency):
        raise Invalid("Give an ISO 4217 currency code.", "invalid_currency")
    if not isinstance(source, str) or not SOURCE.fullmatch(source):
        raise Invalid("Give the source's fixed name.", "invalid_source")
    if not isinstance(source_ref, str) or not SOURCE_REF.fullmatch(source_ref):
        raise Invalid("Give the id of what is charged for.", "invalid_source_ref")
    with transaction.atomic(), audit.batch():
        client = invoices._lock_client(client.pk)
        # guard: unscoped-ok: the charge of this source, written once; the caller checked the person (docstring)
        charge, created = ServiceCharge.objects.get_or_create(
            source=source,
            source_ref=source_ref,
            defaults={
                "client": client,
                "service": service,
                "kind": kind,
                "quantity": quantity,
                "amount_minor": amount_minor,
                "currency": currency,
                "charged_on": cairo_today(),
                "created_by": actor,
            },
        )
        if not created:
            if (charge.client_id, charge.service, charge.kind) != (client.pk, service, kind):
                raise Conflict("This reference was charged for something else.", "source_ref_taken")
            return charge, False
        watch(client)
        audit.record(
            "finance.charge_recorded",
            actor=actor,
            target_type="client",
            target_id=client.pk,
            request=request,
            details={
                "charge_id": str(charge.pk),
                "client_id": str(client.pk),
                "service": charge.service,
                "kind": charge.kind,
                "source": charge.source,
            },
        )
    return charge, True


ADDED, WAITING, UNDONE = "added", "waiting_contract", "reversed"


def standing(source: str, refs) -> dict[str, str]:
    """What became of the charges of this ``source``, by reference; a reference without a charge is not in it.
    ``added``: on an invoice or for the next one. ``waiting_contract``: kept, but no coming invoice can carry it until
    the client has a contract in force. ``reversed``: a person cancelled it, and it is never recorded again. Never an
    amount: the caller shows it to people who may see the thing charged for."""
    # guard: unscoped-ok: the state of the caller's own references, nothing else of the charge
    rows = ServiceCharge.objects.filter(source=source, source_ref__in=[str(ref) for ref in refs])
    rows = list(rows.select_related("client", "reversal"))
    # guard: unscoped-ok: which of them an invoice that is not void carries
    lines = InvoiceLine.objects.filter(charge__in=rows).exclude(invoice__status=Invoice.Status.VOID)
    held = set(lines.values_list("charge_id", flat=True))
    today = cairo_today()
    billable: dict[tuple, bool] = {}
    found = {}
    for row in rows:
        if getattr(row, "reversal", None) is not None:
            found[row.source_ref] = UNDONE
            continue
        if row.pk not in held:
            key = (row.client_id, row.currency)
            if key not in billable:
                billable[key] = _billable(row.client, row.currency, today)
            if not billable[key]:
                found[row.source_ref] = WAITING
                continue
        found[row.source_ref] = ADDED
    return found


# --- reverse ---------------------------------------------------------------------------------------------------------


# Checked by the view before it reads the request or looks anything up: a refused caller gets 403 (audited), never a
# 400 or a 404 that would say whether a charge exists. The service checks again under its locks.
@audit.refusals("finance.charge_reversed", target_type="charge")
def may_reverse(actor, *, request=None) -> None:
    invoices._gate(actor)


def _carrier(charge: ServiceCharge) -> Invoice | None:
    """The issued (or overdue) invoice that carries the charge."""
    # guard: unscoped-ok: the invoice of the charge the service holds under its client's lock
    return Invoice.objects.filter(lines__charge=charge, status__in=invoices.LIVE).first()


@audit.refusals("finance.charge_reversed", target_type="charge")
def reverse(actor, charge_id, *, reason: str, request=None) -> ServiceChargeReversal:
    """Cancels a charge that no issued invoice carries, once. The reason stays on the row."""
    reason = invoices._reason(reason)
    with transaction.atomic(), audit.batch():
        actor, permissions = rbac.lock_actor(actor)
        invoices._require(permissions)
        # guard: unscoped-ok: the charge the caller named; the caller holds finance.manage (scope all)
        charge = ServiceCharge.objects.filter(pk=charge_id).first()
        if charge is None:
            raise NotFound("This charge does not exist.", "not_found")
        client = invoices._lock_client(charge.client_id)
        # guard: unscoped-ok: whether the charge was reversed already, under its client's lock
        if ServiceChargeReversal.objects.filter(charge=charge).exists():
            raise Conflict("This charge has already been reversed.", "already_reversed")
        carrier = _carrier(charge)
        if carrier is not None:
            error = Conflict(
                "An issued invoice carries this charge: void that invoice or issue a credit note.", "charge_invoiced"
            )
            error.extra = {"invoice": str(carrier.pk)}
            raise error
        # guard: unscoped-ok: the drafts that carry the charge, locked after their client
        drafts = Invoice.objects.select_for_update().filter(client=client, status=Invoice.Status.DRAFT)
        # guard: unscoped-ok: the draft lines of the charge the service holds
        carrying = InvoiceLine.objects.filter(charge=charge).values("invoice_id")
        drafts = list(drafts.filter(pk__in=carrying).order_by("id"))
        invoices._step_up(actor, request)
        # guard: unscoped-ok: system write under the client's lock
        reversal = ServiceChargeReversal.objects.create(charge=charge, reason=reason, reversed_by=actor)
        for draft in drafts:
            invoices._mark_newer(draft)
        watch(client)
        audit.record(
            "finance.charge_reversed",
            actor=actor,
            target_type="charge",
            target_id=charge.pk,
            request=request,
            details={
                "charge_id": str(charge.pk),
                "reversal_id": str(reversal.pk),
                "client_id": str(client.pk),
                "service": charge.service,
                "kind": charge.kind,
                "reason_given": True,
            },
        )
    return reversal


# --- the alert "a charge waits for a contract" ------------------------------------------------------------------------


def _waits(client: Client, today: date) -> bool:
    """Whether some charge is ``waiting_for: contract``, as ``_described`` says it: open, on no draft, and in a currency
    no coming invoice can carry."""
    # guard: unscoped-ok: which charges a draft carries, read by the service that bills them
    drafted = InvoiceLine.objects.filter(charge__client=client, invoice__status=Invoice.Status.DRAFT)
    loose = invoices.open_charges(client).exclude(pk__in=drafted.values("charge_id"))
    return any(not _billable(client, currency, today) for currency in set(loose.values_list("currency", flat=True)))


def _waiting_dedupe(client_id) -> str:
    return alerts.default_dedupe(WAITING_KIND, Subject.CLIENT, client_id)


def watch(client: Client) -> None:
    """Opens or clears the client's one alert, in the caller's transaction, which holds the client's row lock."""
    if not _waits(client, cairo_today()):
        alerts.resolve_alert(_waiting_dedupe(client.pk))
        return
    alerts.open_alert(  # seen again (already open): sends nothing
        WAITING_KIND,
        Severity.WARNING,
        subject_type=Subject.CLIENT,
        subject_id=client.pk,
        text=f"{client.name} has a service charge no invoice can carry: it waits for a contract.",
        dedupe=_waiting_dedupe(client.pk),
        audience=VIEW,
        link=overdue.finance_link(client.pk),
    )


def sweep_waiting() -> None:
    """Beat, daily: ``watch`` for every client with a charge on no issued invoice, or with the alert open."""
    # guard: unscoped-ok: system sweep by the beat; nothing is shown
    billed = InvoiceLine.objects.filter(charge__isnull=False, invoice__status__in=invoices.LIVE).values("charge_id")
    # guard: unscoped-ok: as above, system sweep by the beat
    unbilled = ServiceCharge.objects.filter(reversal__isnull=True).exclude(pk__in=billed).order_by()
    # guard: unscoped-ok: the open alerts of this kind, to clear those whose charge no longer waits
    warned = Alert.objects.filter(kind=WAITING_KIND, resolved_at__isnull=True).order_by()
    for client_id in {*unbilled.values_list("client_id", flat=True), *warned.values_list("subject_id", flat=True)}:
        with transaction.atomic(), audit.batch():
            watch(invoices._lock_client(client_id))


# --- reading ---------------------------------------------------------------------------------------------------------


def _billable(client: Client, currency: str, today: date) -> bool:
    """Whether a coming draft can carry an open charge in ``currency``: a contract version is in force this month, or
    was in the month that just closed and that month's invoice for the currency is not issued yet."""
    month = monthly.month_start(today)
    if invoices.segments(client, month):
        return True
    closed = monthly.previous_month(month)
    if not invoices.segments(client, closed):
        return False
    # guard: unscoped-ok: a flag only: whether the closed month is already invoiced in the currency
    issued = Invoice.objects.filter(client=client, period=closed, currency=currency, status__in=invoices.LIVE)
    return not issued.exists()


def listed(user, key: str, client: Client, limit: int) -> tuple[list[dict], bool]:
    """The client's charges, newest first, each with its state; and whether there are more. ``key``: the finance
    permission the caller reads with."""
    rows = ServiceCharge.objects.for_user(user, key).filter(client=client)
    rows = list(rows.select_related("reversal", "created_by").order_by("-created_at", "-id")[: limit + 1])
    return _described(user, key, client, rows[:limit]), len(rows) > limit


def one(user, key: str, charge_id) -> dict:
    row = ServiceCharge.objects.for_user(user, key).select_related("client", "reversal", "created_by").get(pk=charge_id)
    return _described(user, key, row.client, [row])[0]


def _described(user, key: str, client: Client, page: list[ServiceCharge]) -> list[dict]:
    carried: dict = {}
    lines = InvoiceLine.objects.for_user(user, key).filter(charge__in=page).exclude(invoice__status=Invoice.Status.VOID)
    for line in lines.select_related("invoice").order_by("invoice__period", "invoice_id"):
        carried.setdefault(line.charge_id, []).append(line.invoice)
    today = cairo_today()
    billable: dict[str, bool] = {}
    answer = []
    for row in page:
        held = carried.get(row.pk, [])
        billed = next((invoice for invoice in held if invoice.status in invoices.LIVE), None)
        reversal = getattr(row, "reversal", None)
        state = REVERSED if reversal else INVOICED if billed else PENDING
        waiting = None
        if state == PENDING and not held:
            if row.currency not in billable:
                billable[row.currency] = _billable(client, row.currency, today)
            waiting = None if billable[row.currency] else CONTRACT
        answer.append(
            {
                "id": str(row.pk),
                "client": str(row.client_id),
                "service": row.service,
                "kind": row.kind,
                "quantity": row.quantity,
                "amount_minor": row.amount_minor,
                "currency": row.currency,
                "exponent": exponent(row.currency),
                "charged_on": row.charged_on,
                "source": row.source,
                "source_ref": row.source_ref,
                "created_by": row.created_by.name,
                "created_at": row.created_at,
                "state": state,
                "waiting_for": waiting,
                "invoice": _invoice_part(billed) if billed else None,
                "drafts": [_invoice_part(i) for i in held if i.status == Invoice.Status.DRAFT] if not reversal else [],
                "reversal": (
                    {"id": str(reversal.pk), "reason": reversal.reason, "reversed_at": reversal.created_at}
                    if reversal
                    else None
                ),
            }
        )
    return answer


def _invoice_part(invoice: Invoice) -> dict:
    return {
        "id": str(invoice.pk),
        "number": invoice.number,
        "status": invoice.status,
        "period": f"{invoice.period:%Y-%m}",
    }
