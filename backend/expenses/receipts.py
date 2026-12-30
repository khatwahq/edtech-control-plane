"""Receipts: the proof kept with an expense. A receipt is added or marked withdrawn; it is never replaced, changed or
deleted.

**What a file is comes from its own first bytes**, never from its name or the type the browser says. Four types are
taken: PDF, PNG, JPG and WebP. A file is refused when

- its bytes are none of the four (``receipt_type``);
- its name or its declared type says another one (``receipt_mismatch``);
- it also carries the mark of a second format: a PDF header, page markup near the start, or a ZIP directory at the end
  (``receipt_mixed``), so one file cannot be a picture here and something else elsewhere;
- it is empty or above 5 MB.

Only these marks are looked for. Nothing here decodes, renders or converts a file. Its name is not kept or audited.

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
from rbac import services as rbac

from .exceptions import Conflict, Invalid, NotFound
from .models import NOTE_MAX, RECEIPT_MAX_BYTES, Expense, ExpenseReceipt, ExpenseReceiptWithdrawal
from .services import require_manage, step_up, text

MAX_ACTIVE = 5
MAX_TOTAL = 20

FileType = ExpenseReceipt.FileType
CONTENT_TYPES = {
    FileType.PDF: "application/pdf",
    FileType.PNG: "image/png",
    FileType.JPG: "image/jpeg",
    FileType.WEBP: "image/webp",
}
_DECLARED = {**{value: key for key, value in CONTENT_TYPES.items()}, "image/jpg": FileType.JPG}
_SUFFIXES = {"pdf": FileType.PDF, "png": FileType.PNG, "jpg": FileType.JPG, "jpeg": FileType.JPG, "webp": FileType.WEBP}
_UNDECLARED = ("", "application/octet-stream")  # what a browser sends when it does not know

_HEAD = 1024  # where PDF readers look for the header and browsers sniff for markup
_MARKUP = (b"<!doctype", b"<html", b"<head", b"<body", b"<script", b"<iframe", b"<svg", b"<?php")
_ZIP_END, _ZIP_END_SIZE, _ZIP_COMMENT_MAX = b"PK\x05\x06", 22, 0xFFFF


def detect(data: bytes) -> str | None:
    """The type the file's own bytes give, or None."""
    if data.startswith(b"%PDF-"):
        return FileType.PDF
    if data.startswith(b"\x89PNG\r\n\x1a\n") and data[12:16] == b"IHDR":
        return FileType.PNG
    if data.startswith(b"\xff\xd8\xff"):
        return FileType.JPG
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP" and data[12:16] in (b"VP8 ", b"VP8L", b"VP8X"):
        return FileType.WEBP
    return None


def _is_zip(data: bytes) -> bool:
    """A ZIP directory's end record whose comment runs exactly to the end of the file."""
    at = data.rfind(_ZIP_END, max(0, len(data) - _ZIP_END_SIZE - _ZIP_COMMENT_MAX))
    if at < 0 or at + _ZIP_END_SIZE > len(data):
        return False
    return at + _ZIP_END_SIZE + int.from_bytes(data[at + 20 : at + 22], "little") == len(data)


def _mixed(data: bytes, kind: str) -> bool:
    head = data[:_HEAD].lower()
    if kind != FileType.PDF and b"%pdf-" in head:
        return True
    return any(mark in head for mark in _MARKUP) or _is_zip(data)


def checked_type(data: bytes, name: str, declared: str) -> str:
    if not data:
        raise Invalid("This file is empty.", "receipt_empty")
    if len(data) > RECEIPT_MAX_BYTES:
        raise Invalid("This file is too big. A receipt can be up to 5 MB.", "receipt_too_big")
    kind = detect(data)
    if kind is None:
        raise Invalid("Use a PDF, PNG, JPG or WebP file.", "receipt_type")
    suffix = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    declared = declared.split(";")[0].strip().lower()
    if (suffix and _SUFFIXES.get(suffix) != kind) or (declared not in _UNDECLARED and _DECLARED.get(declared) != kind):
        raise Invalid("The file is not the type its name says. Export it again.", "receipt_mismatch")
    if _mixed(data, kind):
        raise Invalid("This file holds more than one format. Export it again.", "receipt_mixed")
    return kind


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
