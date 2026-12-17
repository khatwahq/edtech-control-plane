"""Payments API, PR F4 (design/finance.md §1.3, §7, §9.3), with what each payment pays (PR F4b, decision 48).

| Route | GET | POST |
| --- | --- | --- |
| ``/api/finance/clients/<id>/payments/`` | the client's payments, refunds and reversals | a payment or a refund |
| ``/api/finance/payments/<id>/`` | one payment | |
| ``/api/finance/payments/<id>/reverse/`` | | its reversal, once |
| ``/api/finance/payments/<id>/undo/`` | | ends what the payment was applied to |
| ``/api/finance/payments/<id>/apply/`` | | applies a payment kept as credit, oldest first |

Reading needs ``finance.view`` or ``finance.record_payment``, through ``for_user``; ``finance.view`` sees a payment's
amount (§7.1 lists payments among what it reads; no payment is a client's sales figure). Writing needs
``finance.record_payment`` and a fresh step-up (``finance.payment``). Each write view checks the permission first,
before it reads the request or looks anything up (a refused caller gets 403, audited, never a 400 or a 404).

What a payment pays (``finance.allocations``): recording a payment received applies it to the client's oldest open
invoices in its currency, or asks first (409 ``apply_choice`` / ``currency_not_open``, answered with ``apply``). The
answer of a record, an Apply or an Undo carries ``result``: what happened, for the one plain line the screen shows.
Invoice readers see ``applied_to`` (the active allocations) and ``credit_minor`` (what is left of an unreversed
payment). Allocation amounts and credit are null where they would reveal a commission the reader cannot see.
"""

from __future__ import annotations

from dataclasses import dataclass

from django.db.models import Prefetch
from rest_framework import status
from rest_framework.exceptions import NotFound
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from fleet.models import Client
from rbac import services as rbac

from . import allocations, payments
from .models import PAYMENT_READERS, InvoiceLine, Payment, PaymentAllocation
from .serializers import NoFieldsSerializer, RecordPaymentSerializer, ReversePaymentSerializer
from .server_costs import exponent

PAGE = 200


class _HoldsPaymentReader(BasePermission):
    def has_permission(self, request, view):
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            return True  # a write: the view's first call decides, and audits a refusal
        held = rbac.effective_permissions(request.user)
        return any(key in held for key in PAYMENT_READERS)


def _reader(user) -> str:
    held = rbac.effective_permissions(user)
    return next((key for key in PAYMENT_READERS if key in held), PAYMENT_READERS[0])


def _readable(user):
    reader = _reader(user)
    return (
        Payment.objects.for_user(user, reader)
        .select_related("client", "reversed_by")
        .prefetch_related(
            Prefetch(
                "allocations",
                queryset=PaymentAllocation.objects.for_user(user, reader)
                .filter(undone_at__isnull=True)
                .select_related("invoice")
                .order_by("sequence"),
                to_attr="active_allocations",
            )
        )
    )


def _reversed_by(row: Payment) -> str | None:
    try:
        return str(row.reversed_by.pk)
    except Payment.DoesNotExist:
        return None


@dataclass(frozen=True)
class _Seen:
    """What the reader may be shown about a client's allocations, read once per answer."""

    sees_invoices: bool
    hidden: frozenset  # invoice ids whose amounts the reader may not see (a commission line, no business numbers)
    blocked: frozenset  # payment ids an Undo would refuse (a later payment rests on one of their invoices)
    open_currencies: frozenset  # currencies with an open invoice the reader may apply a payment to


def _seen(user, client_id) -> _Seen:
    permissions = rbac.effective_permissions(user)
    invoice_reader = allocations._reader(permissions)
    if invoice_reader is None:
        return _Seen(False, frozenset(), frozenset(), frozenset())
    hidden = frozenset()
    if allocations.BUSINESS not in permissions:
        hidden = frozenset(
            InvoiceLine.objects.for_user(user, invoice_reader)
            .filter(invoice__client_id=client_id, kind=InvoiceLine.Kind.COMMISSION)
            .values_list("invoice_id", flat=True)
        )
    active = (
        PaymentAllocation.objects.for_user(user, invoice_reader)
        .filter(invoice__client_id=client_id, undone_at__isnull=True, payment__reversed_by__isnull=True)
        .values_list("payment_id", "invoice_id", "sequence")
    )
    by_invoice: dict = {}
    for payment_id, invoice_id, sequence in active:
        by_invoice.setdefault(invoice_id, []).append((payment_id, sequence))
    blocked = set()
    for rows in by_invoice.values():
        latest = max(sequence for _, sequence in rows)
        blocked.update(payment_id for payment_id, sequence in rows if sequence < latest)
    found = allocations.open_invoices(user, invoice_reader, permissions, client_id, lock=False)
    shut = {item.invoice.currency for item in found if item.hidden}
    currencies = {item.invoice.currency for item in found} - shut
    return _Seen(True, hidden, frozenset(blocked), frozenset(currencies))


def _applied(row: Payment, seen: _Seen) -> list[dict]:
    if row.kind != Payment.Kind.PAYMENT or _reversed_by(row) is not None:
        return []  # a reversed payment pays nothing
    shown = []
    for item in row.active_allocations:
        visible = item.invoice_id not in seen.hidden
        shown.append(
            {
                "invoice": str(item.invoice_id),
                "invoice_number": item.invoice.number,
                "amount_minor": item.amount_minor if visible else None,
                "left_minor": item.left_minor if visible else None,
                "applied_at": item.applied_at,
            }
        )
    return shown


def _data(row: Payment, seen: _Seen) -> dict:
    reversed_by = _reversed_by(row)
    answer = {
        "id": str(row.pk),
        "client": {"id": str(row.client_id), "name": row.client.name, "slug": row.client.slug},
        "kind": row.kind,
        "method": row.method,
        "amount_minor": row.amount_minor,
        "currency": row.currency,
        "exponent": exponent(row.currency),
        "received_on": row.received_on,
        "reference": row.reference or None,
        "note": row.note,
        "reverses": str(row.reverses_id) if row.reverses_id else None,
        "reversed_by": reversed_by,
        "reason": row.reason,
        "duplicate_confirmed": row.duplicate_confirmed,
        "duplicate_reason": row.duplicate_reason or None,
        "recorded_by": str(row.recorded_by_id),
        "recorded_at": row.recorded_at,
        "can_undo": False,
        "can_apply": False,
    }
    if seen.sees_invoices:
        applied = _applied(row, seen)
        received = row.kind == Payment.Kind.PAYMENT and reversed_by is None
        answer["applied_to"] = applied
        answer["credit_minor"] = (
            row.amount_minor - sum(item["amount_minor"] for item in applied)
            if received and all(item["amount_minor"] is not None for item in applied)
            else None
        )
        answer["can_undo"] = bool(applied) and row.pk not in seen.blocked
        answer["can_apply"] = received and not applied and row.currency in seen.open_currencies
    return answer


def _one(user, pk) -> dict:
    row = _readable(user).filter(pk=pk).first()
    if row is None:
        raise NotFound
    return _data(row, _seen(user, row.client_id))


def _result(result: allocations.Result) -> dict:
    """What recording or applying did, for the screen's one line: the invoices with what each took and what it still
    owes (the line says "paid in full" at 0), and the credit left."""
    return {
        "outcome": result.outcome,
        "currency": result.currency,
        "exponent": exponent(result.currency),
        "invoices": [
            {
                "id": str(share.invoice.pk),
                "number": share.invoice.number,
                "amount_minor": share.amount,
                "left_minor": share.left,
            }
            for share in result.shares
        ],
        "credit_minor": result.credit,
    }


class _PaymentView(APIView):
    def get_permissions(self):
        return [IsAuthenticated(), _HoldsPaymentReader()]


class ClientPaymentsView(_PaymentView):
    def get(self, request, pk):
        # guard: unscoped-ok: whether the client named exists; the caller reads every client's payments (scope all)
        if not Client.objects.filter(pk=pk).exists():
            raise NotFound
        rows = list(_readable(request.user).filter(client_id=pk).order_by("-received_on", "-recorded_at")[: PAGE + 1])
        seen = _seen(request.user, pk)
        return Response({"results": [_data(row, seen) for row in rows[:PAGE]], "more": len(rows) > PAGE})

    def post(self, request, pk):
        payments.may_record(request.user, request=request._request)
        serializer = RecordPaymentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        payment, result = payments.record(
            request.user,
            pk,
            kind=data["kind"],
            method=data["method"],
            amount_minor=data["amount_minor"],
            currency=data["currency"],
            received_on=data["received_on"],
            reference=data.get("reference"),
            note=data.get("note", ""),
            confirm_duplicate=data.get("confirm_duplicate", False),
            duplicate_reason=data.get("duplicate_reason"),
            apply=data.get("apply"),
            request=request._request,
        )
        answer = _one(request.user, payment.pk)
        answer["result"] = _result(result) if result is not None else None
        return Response(answer, status=status.HTTP_201_CREATED)


class PaymentDetailView(_PaymentView):
    def get(self, request, pk):
        return Response(_one(request.user, pk))


class PaymentReverseView(_PaymentView):
    def post(self, request, pk):
        payments.may_reverse(request.user, request=request._request)
        serializer = ReversePaymentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        reason = serializer.validated_data["reason"]
        reversal = payments.reverse(request.user, pk, reason=reason, request=request._request)
        return Response(_one(request.user, reversal.pk), status=status.HTTP_201_CREATED)


class PaymentApplyView(_PaymentView):
    """``POST {}``: applies a payment kept as credit (or undone) to the oldest open invoices in its currency."""

    def post(self, request, pk):
        allocations.may_apply(request.user, request=request._request)
        NoFieldsSerializer(data=request.data).is_valid(raise_exception=True)
        result = allocations.apply(request.user, pk, request=request._request)
        answer = _one(request.user, pk)
        answer["result"] = _result(result)
        return Response(answer, status=status.HTTP_201_CREATED)


class PaymentUndoView(_PaymentView):
    """``POST {}``: ends exactly what this payment was applied to (kept, marked undone). The answer is the payment, with
    ``result``: the invoices that owe again and the credit the payment now is."""

    def post(self, request, pk):
        allocations.may_undo(request.user, request=request._request)
        NoFieldsSerializer(data=request.data).is_valid(raise_exception=True)
        result = allocations.undo(request.user, pk, request=request._request)
        answer = _one(request.user, pk)
        answer["result"] = {
            "outcome": "undone",
            "invoices": [{"id": str(invoice.pk), "number": invoice.number} for invoice in result.reopened],
            "credit_minor": result.credit,
            "currency": result.currency,
            "exponent": exponent(result.currency),
        }
        return Response(answer)
