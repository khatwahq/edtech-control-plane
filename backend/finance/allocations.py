"""What a payment pays (design/finance.md §1.3; PR F4b, decision 48): **applied automatically, oldest first.**

**The rule (the owner, 17 Dec: "zero thinking").** When a payment received is recorded, the panel applies it to the
client's open invoices **in its currency**, the oldest first (by due date, then number): each in full while the money
lasts, the last one partly. What is left is the client's **credit**, kept on the payment and shown plainly. The person
is asked only when it is not obvious:

- the client has open invoices in **several currencies** (409 ``apply_choice``): apply to the oldest open invoices in
  the payment's currency, or keep it as credit (``apply`` true or false on the request);
- **no open invoice is in the payment's currency** (409 ``currency_not_open``): check the currency, or keep the
  payment as credit (``apply`` false).

With no open invoice at all, the payment is kept as credit and the answer says so in one line; nothing is asked. Both
questions are asked **before** the step-up is spent, as the duplicate warnings are, so answering needs no second code.

**Undo** ends exactly that payment's allocations (each row keeps ``undone_at`` and ``undone_by``; nothing is deleted)
and the invoices owe what they owed before; the money becomes the client's credit. It is refused while something newer
rests on it: a later payment applied to one of the same invoices (409 ``newer_payment``, naming the invoice: undo that
one first). **Apply** puts a payment with no allocation (kept as credit, or undone) on the oldest open invoices in its
currency, the same rule, when the person asks.

**Money.** Integers of minor units only. Each allocation is at most what its invoice still owes; together they are at
most the payment; the database checks both again (migration 0017). Whether an invoice is paid or partly paid is
computed from its allocations (``finance.settlement``), never stored; an allocation that settles an invoice resolves
its overdue warning and proposal in the same transaction (``finance.overdue.clear``).

**Who may.** No new permission and no new step-up purpose: recording, applying and undoing need
``finance.record_payment`` and the payment's own step-up (``finance.payment``), as recording a payment does. Reading
invoices (``finance.view`` or ``finance.manage``) is needed to apply or undo, since the person is shown the invoices;
a recorder without it records the payment as credit (``no_invoice_access``). An open invoice that carries a commission
line reveals the client's sales through what it owes, so without ``clients.business_metrics`` nothing is applied when
one is among them (the payment is kept as credit: ``commission_hidden``), and Apply and Undo are refused (403
``business_numbers_hidden``), the rule issuing and crediting follow.

**Audit** (``finance.payment_applied``, ``finance.payment_apply_undone``): ids, the invoices' numbers, which ones were
paid in full and whether a credit is left. **Never an amount** (design/finance.md §7.3: ``audit.view`` holders are not
finance readers): the amounts stay on the allocation rows, for finance readers.

Lock order (DEVELOPMENT.md, "Lock order", step 2f): the actor (step 1), the ``Client`` row (step 2b), the client's
issued and overdue ``Invoice`` rows by ascending id, the ``Payment`` row, its ``PaymentAllocation`` rows, then the
session (step 3), the step-up, the writes, the alerts (step 2d) and the audit events (last, ``audit.batch``). The client
lock serialises every payment write of one client, so two payments recorded at once are applied one after the other.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from django.db import IntegrityError, transaction
from django.db.models import Max, Sum
from django.utils import timezone

from audit import services as audit
from rbac import services as rbac

from . import invoices, overdue, payments
from .exceptions import Conflict, Forbidden, NotFound
from .models import READERS, RECORD_PAYMENT, CreditNote, Invoice, InvoiceLine, Payment, PaymentAllocation

BUSINESS = "clients.business_metrics"
Kind = Payment.Kind
LIVE = invoices.LIVE

# What happened to a payment received when it was recorded (``Result.outcome``).
APPLIED = "applied"  # applied to one invoice or more (a credit may be left)
NO_OPEN_INVOICE = "no_open_invoice"  # the client owes nothing: kept as credit
KEPT = "kept"  # the person chose to keep it as credit
NO_INVOICE_ACCESS = "no_invoice_access"  # the recorder may not read invoices: kept as credit
COMMISSION_HIDDEN = "commission_hidden"  # an open invoice reveals the commission to this recorder: kept as credit
OUTCOMES = (APPLIED, NO_OPEN_INVOICE, KEPT, NO_INVOICE_ACCESS, COMMISSION_HIDDEN)


@dataclass(frozen=True)
class Open:
    """An issued or overdue invoice that still owes something, as read under its lock."""

    invoice: Invoice
    owed: int  # what is still owed: the total minus its credit notes minus its allocations (payments not reversed)
    hidden: bool  # it carries a commission line and the reader lacks the business numbers


@dataclass(frozen=True)
class Share:
    invoice: Invoice
    amount: int
    left: int  # what the invoice still owes after this share (0: paid in full)


@dataclass
class Result:
    outcome: str
    currency: str
    amount: int
    shares: list[Share] = field(default_factory=list)

    @property
    def credit(self) -> int:
        return self.amount - sum(share.amount for share in self.shares)


@dataclass(frozen=True)
class UndoResult:
    currency: str
    credit: int
    reopened: list[Invoice]


def split(amount: int, owed: list[int]) -> list[int]:
    """The payment's ``amount`` over invoices owing ``owed`` (in order): each takes what it owes while the money lasts.
    Integers only; every share is at most what its invoice owes, and together they are at most ``amount``."""
    if type(amount) is not int or amount < 0 or any(type(value) is not int or value < 0 for value in owed):
        raise ValueError("whole numbers of minor units, not below zero")
    shares, rest = [], amount
    for value in owed:
        take = min(rest, value)
        shares.append(take)
        rest -= take
    return shares


def _reader(permissions: dict) -> str | None:
    return next((key for key in READERS if key in permissions), None)


def _sums(queryset, column: str) -> dict:
    rows = queryset.order_by().values("invoice_id").annotate(total=Sum(column)).values_list("invoice_id", "total")
    return dict(rows)


def open_invoices(user, reader: str, permissions: dict, client_id, *, lock: bool) -> list[Open]:
    """The client's issued and overdue invoices that still owe something, the oldest first (by due date, then number),
    read for ``user`` with ``reader``. With ``lock``, every issued and overdue invoice of the client is locked first,
    by ascending id (the fixed order), so the sums read next cannot move under the caller."""
    rows = Invoice.objects.for_user(user, reader).filter(client_id=client_id, status__in=LIVE)
    found = list(rows.select_for_update().order_by("pk")) if lock else list(rows.order_by("pk"))
    if not found:
        return []
    ids = [row.pk for row in found]
    credited = _sums(CreditNote.objects.for_user(user, reader).filter(invoice_id__in=ids), "amount_minor")
    applied = _sums(
        PaymentAllocation.objects.for_user(user, reader).filter(
            invoice_id__in=ids, undone_at__isnull=True, payment__reversed_by__isnull=True
        ),
        "amount_minor",
    )
    commission = set(
        InvoiceLine.objects.for_user(user, reader)
        .filter(invoice_id__in=ids, kind=InvoiceLine.Kind.COMMISSION)
        .values_list("invoice_id", flat=True)
    )
    result = []
    for row in found:
        owed = max(0, row.total_minor - credited.get(row.pk, 0) - applied.get(row.pk, 0))
        if owed > 0:
            result.append(Open(row, owed, row.pk in commission and BUSINESS not in permissions))
    result.sort(key=_oldest_first)
    return result


def _oldest_first(item: Open) -> tuple:
    invoice = item.invoice
    return (invoice.due_on is None, invoice.due_on, invoice.number, invoice.pk)


def _currencies(found: list[Open]) -> list[str]:
    return sorted({item.invoice.currency for item in found})


def _plan(found: list[Open], currency: str, amount: int) -> list[Share]:
    mine = [item for item in found if item.invoice.currency == currency]
    shares = []
    for item, take in zip(mine, split(amount, [item.owed for item in mine]), strict=True):
        if take > 0:
            shares.append(Share(item.invoice, take, item.owed - take))
    return shares


def _choice(currency: str, found: list[Open]) -> Conflict:
    listed = _currencies(found)
    error = Conflict(
        f"This client has open invoices in {', '.join(listed)}: apply this {currency} payment to the oldest open "
        f"{currency} invoices, or keep it as credit.",
        "apply_choice",
    )
    error.extra = {"currencies": listed}
    return error


def _not_open(currency: str, found: list[Open]) -> Conflict:
    listed = _currencies(found)
    error = Conflict(
        f"No open invoice of this client is in {currency} (they are in {', '.join(listed)}): check the currency, or "
        "keep the payment as credit.",
        "currency_not_open",
    )
    error.extra = {"currencies": listed}
    return error


def prepare(actor, permissions: dict, client, *, currency: str, amount: int, apply: bool | None) -> Result:
    """What recording a payment received will do, decided under the client's lock (held by the caller) and the locks
    on its open invoices (taken here), before the step-up: the allocations, or why it is kept as credit. Raises the
    two questions (409 ``apply_choice``, ``currency_not_open``) when ``apply`` is not given and the answer is not
    obvious."""
    reader = _reader(permissions)
    if reader is None:
        return Result(NO_INVOICE_ACCESS, currency, amount)
    found = open_invoices(actor, reader, permissions, client.pk, lock=True)
    if not found:
        return Result(NO_OPEN_INVOICE, currency, amount)
    currencies = _currencies(found)
    if currency not in currencies:
        if apply is False:
            return Result(KEPT, currency, amount)
        raise _not_open(currency, found)
    if len(currencies) > 1 and apply is None:
        raise _choice(currency, found)
    if apply is False:
        return Result(KEPT, currency, amount)
    if any(item.hidden for item in found if item.invoice.currency == currency):
        return Result(COMMISSION_HIDDEN, currency, amount)
    return Result(APPLIED, currency, amount, _plan(found, currency, amount))


def write(actor, payment: Payment, result: Result, *, how: str, request=None) -> Result:
    """Inserts the planned allocations under the caller's client and invoice locks, bumps each invoice's version,
    resolves the overdue alerts of the invoices it settles and records ``finance.payment_applied``."""
    if result.outcome != APPLIED or not result.shares:
        return result
    now = timezone.now()
    highest = (
        PaymentAllocation.objects.for_user(actor, RECORD_PAYMENT)
        .filter(payment__client_id=payment.client_id)
        .aggregate(highest=Max("sequence", default=0))["highest"]
    )
    try:
        with transaction.atomic():
            for sequence, share in enumerate(result.shares, start=highest + 1):
                PaymentAllocation.objects.create(
                    payment=payment,
                    invoice=share.invoice,
                    amount_minor=share.amount,
                    left_minor=share.left,
                    sequence=sequence,
                    applied_by=actor,
                    applied_at=now,
                )
    except IntegrityError:  # the database says no (a rule above, read again): nothing was written
        raise Conflict("This payment could not be applied: reload and look again.", "apply_refused") from None
    for share in result.shares:
        share.invoice.version += 1
        share.invoice.save()
        if share.left == 0:
            overdue.clear(share.invoice)  # nothing is owed now: the warning and the proposal resolve
    audit.record(
        "finance.payment_applied",
        actor=actor,
        target_type="payment",
        target_id=payment.pk,
        request=request,
        details={
            "payment_id": str(payment.pk),
            "client_id": str(payment.client_id),
            "how": how,
            "invoice_ids": [str(share.invoice.pk) for share in result.shares],
            "invoice_numbers": [share.invoice.number for share in result.shares],
            "paid_in_full": [share.left == 0 for share in result.shares],
            "credit_left": result.credit > 0,
        },
    )
    return result


# --- apply and undo, by hand ------------------------------------------------------------------------------------------


def _require(permissions: dict) -> str:
    """The payment write permission and a way to read invoices; returns the key to read invoices with."""
    if RECORD_PAYMENT not in permissions:
        raise Forbidden(f"You need the {RECORD_PAYMENT} permission.", "permission_denied")
    reader = _reader(permissions)
    if reader is None:
        raise Forbidden("You need to be allowed to see invoices to apply a payment.", "permission_denied")
    return reader


def _gate(actor) -> None:
    _require(rbac.effective_permissions(actor))


# Checked by the view before it reads the request or looks anything up: a refused caller gets 403 (audited), never a
# 404 that would say whether a payment exists. The service checks again under its locks.
@audit.refusals("finance.payment_applied", target_type="payment")
def may_apply(actor, *, request=None) -> None:
    _gate(actor)


@audit.refusals("finance.payment_apply_undone", target_type="payment")
def may_undo(actor, *, request=None) -> None:
    _gate(actor)


def _hidden_refusal() -> Forbidden:
    return Forbidden(
        f"An invoice here carries a commission line: you also need the {BUSINESS} permission.",
        "business_numbers_hidden",
    )


def _locked(actor, payment_id):
    """Locks the actor, the payment's client, the client's open invoices (by id) and the payment, in that order."""
    actor, permissions = rbac.lock_actor(actor)
    reader = _require(permissions)
    found = Payment.objects.for_user(actor, RECORD_PAYMENT).filter(pk=payment_id)
    client_id = found.values_list("client_id", flat=True).first()
    if client_id is None:
        raise NotFound("This payment does not exist.", "not_found")
    client = payments._lock_client(client_id)
    owing = open_invoices(actor, reader, permissions, client.pk, lock=True)
    payment = Payment.objects.for_user(actor, RECORD_PAYMENT).select_for_update(no_key=True).get(pk=payment_id)
    return actor, permissions, reader, owing, payment


def _reversed(actor, payment: Payment) -> bool:
    return Payment.objects.for_user(actor, RECORD_PAYMENT).filter(reverses=payment).exists()


@audit.refusals("finance.payment_applied", target_type="payment")
def apply(actor, payment_id, *, request=None) -> Result:
    """Applies a payment that has no allocation (kept as credit, or undone) to the client's oldest open invoices in its
    currency: the rule recording follows, asked for by a person."""
    with transaction.atomic(), audit.batch():
        actor, _, reader, found, payment = _locked(actor, payment_id)
        if payment.kind != Kind.PAYMENT:
            raise Conflict("Only a payment received pays an invoice, not a refund or a reversal.", "not_a_payment")
        if _reversed(actor, payment):
            raise Conflict("This payment was reversed: it pays nothing.", "payment_reversed")
        mine = PaymentAllocation.objects.for_user(actor, reader).filter(payment=payment, undone_at__isnull=True)
        if mine.exists():
            raise Conflict("This payment is applied already: undo it first.", "already_applied")
        if not any(item.invoice.currency == payment.currency for item in found):
            raise Conflict(f"No open invoice of this client is in {payment.currency}.", "nothing_to_apply")
        if any(item.hidden for item in found if item.invoice.currency == payment.currency):
            raise _hidden_refusal()
        payments._step_up(actor, request)
        shares = _plan(found, payment.currency, payment.amount_minor)
        result = Result(APPLIED, payment.currency, payment.amount_minor, shares)
        return write(actor, payment, result, how="by_hand", request=request)


def lock_payment_invoices(actor, payment_id) -> None:
    """Locks, by ascending id, the invoices that the payment's active shares touch: before the payment itself, in the
    fixed lock order. Read through the shares (scoped by finance.record_payment), so a record-only actor can lock them
    too without ever reading an invoice."""
    list(
        PaymentAllocation.objects.for_user(actor, RECORD_PAYMENT)
        .filter(payment_id=payment_id, undone_at__isnull=True)
        .select_related("invoice")
        .select_for_update(of=("invoice",))
        .order_by("invoice_id")
    )


def lock_active(actor, payment: Payment) -> list[PaymentAllocation]:
    """Locks the active shares after the client, invoices and payment are locked."""
    return list(
        PaymentAllocation.objects.for_user(actor, RECORD_PAYMENT)
        .filter(payment=payment, undone_at__isnull=True)
        .select_related("invoice")
        .select_for_update(of=("self",))
        .order_by("sequence")
    )


def require_no_newer(actor, rows: list[PaymentAllocation], *, show_invoices: bool) -> None:
    if not rows:
        return
    since = {row.invoice_id: row.sequence for row in rows}
    later = (
        PaymentAllocation.objects.for_user(actor, RECORD_PAYMENT)
        .filter(invoice_id__in=since, undone_at__isnull=True, payment__reversed_by__isnull=True)
        .values_list("invoice_id", "sequence", "invoice__number")
    )
    blocking = sorted({number for invoice_id, sequence, number in later if sequence > since[invoice_id]})
    if not blocking:
        return
    if not show_invoices:
        raise Conflict("A later payment must be undone first.", "newer_payment")
    error = Conflict(
        f"A later payment was applied to {', '.join(blocking)} after this one: undo that one first.",
        "newer_payment",
    )
    error.extra = {"invoices": blocking}
    raise error


def end_allocations(actor, rows: list[PaymentAllocation]) -> None:
    """Ends every active share of a locked payment and invalidates outstanding invoice sweep reads."""
    now = timezone.now()
    for row in rows:
        row.undone_at = now
        row.undone_by = actor
        row.save()
        row.invoice.version += 1
        row.invoice.save()


@audit.refusals("finance.payment_apply_undone", target_type="payment")
def undo(actor, payment_id, *, request=None) -> UndoResult:
    """Ends this payment's active allocations and captures which invoices reopened and the resulting credit."""
    with transaction.atomic(), audit.batch():
        actor, permissions, reader, owing, payment = _locked(actor, payment_id)
        if _reversed(actor, payment):
            raise Conflict("This payment was reversed: it pays nothing already.", "payment_reversed")
        rows = lock_active(actor, payment)
        if not rows:
            raise Conflict("This payment is not applied to any invoice.", "nothing_to_undo")
        require_no_newer(actor, rows, show_invoices=True)
        invoice_ids = [row.invoice_id for row in rows]
        if BUSINESS not in permissions and (
            InvoiceLine.objects.for_user(actor, reader)
            .filter(invoice_id__in=invoice_ids, kind=InvoiceLine.Kind.COMMISSION)
            .exists()
        ):
            raise _hidden_refusal()
        payments._step_up(actor, request)
        end_allocations(actor, rows)
        already_open = {item.invoice.pk for item in owing}
        affected = set(invoice_ids)
        reopened = [
            item.invoice
            for item in open_invoices(actor, reader, permissions, payment.client_id, lock=False)
            if item.invoice.pk in affected and item.invoice.pk not in already_open
        ]
        audit.record(
            "finance.payment_apply_undone",
            actor=actor,
            target_type="payment",
            target_id=payment.pk,
            request=request,
            details={
                "payment_id": str(payment.pk),
                "client_id": str(payment.client_id),
                "invoice_ids": [str(row.invoice_id) for row in rows],
                "invoice_numbers": [row.invoice.number for row in rows],
            },
        )
        return UndoResult(payment.currency, payment.amount_minor, reopened)
