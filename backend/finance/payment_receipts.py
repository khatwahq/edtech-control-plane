"""Receipts of a payment or refund: the proof kept with it (owner, 25 Dec), exactly as an expense's
(``expenses.receipts``). One is added or marked withdrawn; it is never replaced, changed or deleted, and no payment
changes with it. What is taken: ``core.receipt_files``. The file's name is not kept or audited.

Writes need ``finance.record_payment`` and a fresh step-up (``finance.payment``), and are audited with ids, the type
and the size. A payment has at most ``MAX_ACTIVE`` receipts that count and ``MAX_TOTAL`` with the withdrawn ones. A
reversal takes none: the receipt goes with the payment it cancels, which keeps its own.

Lock order (DEVELOPMENT.md): the actor, the client, the payment, then the session, the step-up, the write and the
audit event.
"""

from __future__ import annotations

import hashlib

from django.db import transaction
from django.utils import timezone

from audit import services as audit
from core import receipt_files
from rbac import services as rbac

from .exceptions import Conflict, Invalid, NotFound
from .models import NOTE_MAX, Payment, PaymentReceipt, PaymentReceiptWithdrawal
from .payments import _gate, _lock_payment, _require, _step_up, _text

MAX_ACTIVE = 5
MAX_TOTAL = 20


# Checked by the view before it reads the file or looks anything up (403, audited); checked again under the lock.
@audit.refusals("finance.payment_receipt_added", target_type="payment")
def may_add(actor, *, request=None) -> None:
    _gate(actor)


@audit.refusals("finance.payment_receipt_withdrawn", target_type="payment")
def may_withdraw(actor, *, request=None) -> None:
    _gate(actor)


@audit.refusals("finance.payment_receipt_added", target_type="payment")
def add(actor, payment_id, *, data: bytes, name: str = "", declared: str = "", request=None) -> PaymentReceipt:
    kind = receipt_files.checked_type(data, name, declared, Invalid)
    digest = hashlib.sha256(data).hexdigest()
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions)
        payment = _lock_payment(payment_id)
        if payment.kind == Payment.Kind.REVERSAL:
            raise Conflict("A receipt goes with the payment, not with its reversal.", "receipt_on_reversal")
        # guard: unscoped-ok: the locked payment's own receipts, counted
        kept = PaymentReceipt.objects.filter(payment=payment)
        active = kept.filter(withdrawal__isnull=True)
        if active.filter(sha256=digest).exists():
            raise Conflict("This file is already a receipt of this payment.", "receipt_repeated")
        if active.count() >= MAX_ACTIVE or kept.count() >= MAX_TOTAL:
            raise Conflict("This payment cannot take more receipts.", "too_many_receipts")
        _step_up(actor, request)
        # guard: unscoped-ok: system write under the payment lock
        row = PaymentReceipt.objects.create(
            payment=payment,
            file_type=kind,
            content=data,
            size=len(data),
            sha256=digest,
            added_by=actor,
            added_at=timezone.now(),
        )
        audit.record(
            "finance.payment_receipt_added",
            actor=actor,
            target_type="payment",
            target_id=payment.pk,
            request=request,
            details={
                "payment_id": str(payment.pk),
                "client_id": str(payment.client_id),
                "receipt_id": str(row.pk),
                "file_type": str(kind),
                "size": row.size,
            },
        )
    return row


@audit.refusals("finance.payment_receipt_withdrawn", target_type="payment")
def withdraw(actor, payment_id, receipt_id, *, reason: str, request=None) -> PaymentReceiptWithdrawal:
    reason = _text(reason, NOTE_MAX)
    if not reason:
        raise Invalid("Give the reason for the withdrawal.", "reason_required")
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions)
        payment = _lock_payment(payment_id)
        # guard: unscoped-ok: the locked payment's own receipt
        receipt = PaymentReceipt.objects.defer("content").filter(payment=payment, pk=receipt_id).first()
        if receipt is None:
            raise NotFound("This payment has no such receipt.", "not_found")
        # guard: unscoped-ok: whether the receipt was withdrawn already, under the payment lock
        if PaymentReceiptWithdrawal.objects.filter(receipt=receipt).exists():
            raise Conflict("This receipt has already been withdrawn.", "already_withdrawn")
        _step_up(actor, request)
        # guard: unscoped-ok: system write under the payment lock
        row = PaymentReceiptWithdrawal.objects.create(
            receipt=receipt, reason=reason, withdrawn_by=actor, withdrawn_at=timezone.now()
        )
        audit.record(
            "finance.payment_receipt_withdrawn",
            actor=actor,
            target_type="payment",
            target_id=payment.pk,
            request=request,
            details={
                "payment_id": str(payment.pk),
                "client_id": str(payment.client_id),
                "receipt_id": str(receipt.pk),
                "reason_given": True,
            },
        )
    return row
