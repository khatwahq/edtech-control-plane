"""Receipts: the proof kept with an expense. A receipt is added or marked withdrawn; it is never replaced, changed or
deleted.

What a file is comes from its own first bytes, and four types are taken, 5 MB at most (``core.receipt_files``). Its
name is not kept or audited.

Writes need ``finance.expenses.manage`` and a fresh step-up (``finance.expenses``), and are audited with ids, the type
and the size. An expense has at most ``MAX_ACTIVE`` receipts that count and ``MAX_TOTAL`` with the withdrawn ones,
which stay in the database for good.

Lock order (DEVELOPMENT.md): the actor, the expense, then the session, the step-up, the write and the audit event.
"""

from __future__ import annotations

import hashlib

from django.db import transaction
from django.utils import timezone

from audit import services as audit
from core import receipt_files
from rbac import services as rbac

from .exceptions import Conflict, Invalid, NotFound
from .models import NOTE_MAX, Expense, ExpenseReceipt, ExpenseReceiptWithdrawal
from .services import require_manage, step_up, text

MAX_ACTIVE = 5
MAX_TOTAL = 20

CONTENT_TYPES = receipt_files.CONTENT_TYPES


def checked_type(data: bytes, name: str, declared: str) -> str:
    return receipt_files.checked_type(data, name, declared, Invalid)


# Checked by the view before it reads the file or looks anything up (403, audited); checked again under the lock.
@audit.refusals("finance.expense_receipt_added", target_type="expense")
def may_add(actor, *, request=None) -> None:
    require_manage(rbac.effective_permissions(actor))


@audit.refusals("finance.expense_receipt_withdrawn", target_type="expense")
def may_withdraw(actor, *, request=None) -> None:
    require_manage(rbac.effective_permissions(actor))


def _locked_expense(expense_id) -> Expense:
    # guard: unscoped-ok: the expense named, locked; the caller holds finance.expenses.manage (scope all)
    expense = Expense.objects.select_for_update(no_key=True).filter(pk=expense_id).first()
    if expense is None:
        raise NotFound("This expense does not exist.", "not_found")
    return expense


@audit.refusals("finance.expense_receipt_added", target_type="expense")
def add(actor, expense_id, *, data: bytes, name: str = "", declared: str = "", request=None) -> ExpenseReceipt:
    kind = checked_type(data, name, declared)
    digest = hashlib.sha256(data).hexdigest()
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        require_manage(permissions)
        expense = _locked_expense(expense_id)
        if expense.kind == Expense.Kind.REVERSAL:
            raise Conflict("A receipt goes with the expense, not with its reversal.", "receipt_on_reversal")
        # guard: unscoped-ok: the locked expense's own receipts, counted
        kept = ExpenseReceipt.objects.filter(expense=expense)
        active = kept.filter(withdrawal__isnull=True)
        if active.filter(sha256=digest).exists():
            raise Conflict("This file is already a receipt of this expense.", "receipt_repeated")
        if active.count() >= MAX_ACTIVE or kept.count() >= MAX_TOTAL:
            raise Conflict("This expense cannot take more receipts.", "too_many_receipts")
        step_up(actor, request)
        # guard: unscoped-ok: system write under the expense lock
        row = ExpenseReceipt.objects.create(
            expense=expense,
            file_type=kind,
            content=data,
            size=len(data),
            sha256=digest,
            added_by=actor,
            added_at=timezone.now(),
        )
        audit.record(
            "finance.expense_receipt_added",
            actor=actor,
            target_type="expense",
            target_id=expense.pk,
            request=request,
            details={
                "expense_id": str(expense.pk),
                "receipt_id": str(row.pk),
                "file_type": str(kind),
                "size": row.size,
            },
        )
    return row


@audit.refusals("finance.expense_receipt_withdrawn", target_type="expense")
def withdraw(actor, expense_id, receipt_id, *, reason: str, request=None) -> ExpenseReceiptWithdrawal:
    reason = text(reason, NOTE_MAX)
    if not reason:
        raise Invalid("Give the reason for the withdrawal.", "reason_required")
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        require_manage(permissions)
        expense = _locked_expense(expense_id)
        # guard: unscoped-ok: the locked expense's own receipt
        receipt = ExpenseReceipt.objects.defer("content").filter(expense=expense, pk=receipt_id).first()
        if receipt is None:
            raise NotFound("This expense has no such receipt.", "not_found")
        # guard: unscoped-ok: whether the receipt was withdrawn already, under the expense lock
        if ExpenseReceiptWithdrawal.objects.filter(receipt=receipt).exists():
            raise Conflict("This receipt has already been withdrawn.", "already_withdrawn")
        step_up(actor, request)
        # guard: unscoped-ok: system write under the expense lock
        row = ExpenseReceiptWithdrawal.objects.create(
            receipt=receipt, reason=reason, withdrawn_by=actor, withdrawn_at=timezone.now()
        )
        audit.record(
            "finance.expense_receipt_withdrawn",
            actor=actor,
            target_type="expense",
            target_id=expense.pk,
            request=request,
            details={"expense_id": str(expense.pk), "receipt_id": str(receipt.pk), "reason_given": True},
        )
    return row
