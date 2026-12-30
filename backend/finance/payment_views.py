"""Payments API, PR F4 (design/finance.md §1.3, §7, §9.3). No screen uses it yet (F7).

| Route | GET | POST |
| --- | --- | --- |
| ``/api/finance/clients/<id>/payments/`` | the client's payments, refunds and reversals | a payment or a refund |
| ``/api/finance/payments/<id>/`` | one payment | |
| ``/api/finance/payments/<id>/reverse/`` | | its reversal, once |
| ``/api/finance/payments/<id>/service/`` | | which service it is for (a correction; the row never changes) |
| ``/api/finance/payments/<id>/purpose/`` | | what it is for (the same) |
| ``/api/finance/payments/<id>/allocations/`` | | an invoice it pays, with a part of it |
| ``/api/finance/allocations/<id>/cancel/`` | | takes that back, once, with a reason |
| ``/api/finance/clients/<id>/open-invoices/`` | what a payment could pay (``finance.view``; suggestions only) | |

Reading needs ``finance.view`` or ``finance.record_payment``, through ``for_user``; ``finance.view`` sees a payment's
amount (§7.1 lists payments among what it reads; no payment is a client's sales figure). Writing needs
``finance.record_payment`` and a fresh step-up (``finance.payment``). Each write view checks the permission first,
before it reads the request or looks anything up (a refused caller gets 403, audited, never a 400 or a 404).

A payment shows its ``allocations`` and ``unallocated_minor``, what of it pays no invoice yet (null for a refund and a
reversal, 0 once reversed). An invoice whose total is hidden (a commission line, without ``clients.business_metrics``)
is not named beside a payment, whose amount would tell that total: such a link is left out, ``allocations_hidden`` is
true and ``unallocated_minor`` is null.

``receipts``: the proofs kept with it (``finance.payment_receipt_views``), withdrawn ones marked, never their files.

``fx_rate`` (a decimal string) and ``converted`` (the amount in EGP) are shown wherever the amount is; both are null for
another currency without a rate, and an EGP payment is its own ``converted`` (``finance.payment_fx``).
"""

from __future__ import annotations

import re

from django.db.models import Prefetch
from rest_framework import status
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from fleet.models import Client
from rbac import services as rbac

from . import allocations, books, payment_fx, payments
from .models import (
    CURRENCY,
    PAYMENT_READERS,
    VIEW,
    Payment,
    PaymentAllocation,
    PaymentReceipt,
    PaymentReceiptWithdrawal,
)
from .payment_service import with_service
from .serializers import (
    MAX_MINOR,
    AllocatePaymentSerializer,
    CancelAllocationSerializer,
    PaymentPurposeSerializer,
    PaymentServiceSerializer,
    RecordPaymentSerializer,
    ReversePaymentSerializer,
)
from .server_costs import exponent

BUSINESS = "clients.business_metrics"
RECEIPT_PEOPLE = ("added_by", "withdrawal__withdrawn_by")  # what ``receipt_data`` reads beside the receipt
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
        with_service(Payment.objects.for_user(user, reader))
        .select_related("client", "reversed_by")
        .prefetch_related(
            Prefetch(
                "allocations",
                queryset=allocations.with_parties(PaymentAllocation.objects.for_user(user, reader)),
                to_attr="links",
            ),
            Prefetch(
                "receipts",  # never their bytes
                queryset=PaymentReceipt.objects.for_user(user, reader).select_related(*RECEIPT_PEOPLE).defer("content"),
                to_attr="scoped_receipts",
            ),
        )
    )


def _reversed_by(row: Payment) -> str | None:
    try:
        return str(row.reversed_by.pk)
    except Payment.DoesNotExist:
        return None


def _hidden(user, rows: list[Payment]) -> set:
    """The invoices these payments pay whose totals the reader may not see."""
    if BUSINESS in rbac.effective_permissions(user):
        return set()
    return allocations.sales_invoices(link.invoice_id for row in rows for link in row.links)


def _allocation_part(row: Payment, hidden: set) -> dict:
    shown = [link for link in row.links if link.invoice_id not in hidden]
    counted = [link for link in row.links if allocations.state(link) == allocations.COUNTED]
    if row.kind != Payment.Kind.PAYMENT or len(shown) < len(row.links):
        left = None
    elif _reversed_by(row):
        left = 0
    else:
        left = row.amount_minor - sum(link.amount_minor for link in counted)
    return {
        "allocations": [allocations.data(link) for link in shown],
        "allocations_hidden": len(shown) < len(row.links),
        "unallocated_minor": left,
    }


def receipt_data(row: PaymentReceipt) -> dict:
    """A receipt without its file, as an expense's is shown."""
    try:
        withdrawal = row.withdrawal
    except PaymentReceiptWithdrawal.DoesNotExist:
        withdrawal = None
    return {
        "id": str(row.pk),
        "type": row.file_type,
        "size": row.size,
        "sha256": row.sha256,
        "added_at": row.added_at,
        "added_by": str(row.added_by_id),
        "added_by_name": row.added_by.name,
        "withdrawn": withdrawal is not None,
        "withdrawn_at": withdrawal.withdrawn_at if withdrawal else None,
        "withdrawn_by": str(withdrawal.withdrawn_by_id) if withdrawal else None,
        "withdrawn_by_name": withdrawal.withdrawn_by.name if withdrawal else None,
        "withdrawn_reason": withdrawal.reason if withdrawal else "",
    }


def _data(row: Payment, hidden: set) -> dict:
    return {
        "id": str(row.pk),
        "client": {"id": str(row.client_id), "name": row.client.name, "slug": row.client.slug},
        "kind": row.kind,
        "method": row.method,
        "purpose": row.purpose_now or None,
        "purpose_from": row.purpose_from or None,  # "tag": classified or corrected later; "row": said when recorded
        "purpose_version": row.purpose_version,  # named by the next correction
        "service": row.service or None,
        "service_from": row.service_from or None,  # "tag": a person said it; "purpose": from the purpose
        "service_version": row.service_version,  # named by the next correction
        "amount_minor": row.amount_minor,
        "currency": row.currency,
        "exponent": exponent(row.currency),
        **payment_fx.data(row),
        "received_on": row.received_on,
        "reference": row.reference or None,
        "note": row.note,
        "reverses": str(row.reverses_id) if row.reverses_id else None,
        "reversed_by": _reversed_by(row),
        "reason": row.reason,
        "duplicate_confirmed": row.duplicate_confirmed,
        "duplicate_reason": row.duplicate_reason or None,
        "recorded_by": str(row.recorded_by_id),
        "recorded_at": row.recorded_at,
        "receipts": [receipt_data(receipt) for receipt in row.scoped_receipts],
        **_allocation_part(row, hidden),
    }


def _one(user, pk) -> dict:
    row = _readable(user).filter(pk=pk).first()
    if row is None:
        raise NotFound
    return _data(row, _hidden(user, [row]))


class _PaymentView(APIView):
    def get_permissions(self):
        return [IsAuthenticated(), _HoldsPaymentReader()]


class ClientPaymentsView(_PaymentView):
    def get(self, request, pk):
        # guard: unscoped-ok: whether the client named exists; the caller reads every client's payments (scope all)
        if not Client.objects.filter(pk=pk).exists():
            raise NotFound
        rows = list(_readable(request.user).filter(client_id=pk).order_by("-received_on", "-recorded_at")[: PAGE + 1])
        hidden = _hidden(request.user, rows)
        return Response({"results": [_data(row, hidden) for row in rows[:PAGE]], "more": len(rows) > PAGE})

    def post(self, request, pk):
        payments.may_record(request.user, request=request._request)
        serializer = RecordPaymentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        payment = payments.record(
            request.user,
            pk,
            kind=data["kind"],
            method=data["method"],
            purpose=data.get("purpose"),
            service=data.get("service"),
            amount_minor=data["amount_minor"],
            currency=data["currency"],
            fx_rate=data.get("fx_rate"),
            received_on=data["received_on"],
            reference=data.get("reference"),
            note=data.get("note", ""),
            confirm_duplicate=data.get("confirm_duplicate", False),
            duplicate_reason=data.get("duplicate_reason"),
            invoice=data.get("invoice"),
            allocate_minor=data.get("allocate_minor"),
            request=request._request,
        )
        return Response(_one(request.user, payment.pk), status=status.HTTP_201_CREATED)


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


class PaymentServiceView(_PaymentView):
    def post(self, request, pk):
        payments.may_tag_service(request.user, request=request._request)
        serializer = PaymentServiceSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        payments.tag_service(
            request.user, pk, service=data["service"], version=data.get("version"), request=request._request
        )
        return Response(_one(request.user, pk))


class PaymentPurposeView(_PaymentView):
    def post(self, request, pk):
        payments.may_tag_purpose(request.user, request=request._request)
        serializer = PaymentPurposeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        payments.tag_purpose(
            request.user, pk, purpose=data["purpose"], version=data.get("version"), request=request._request
        )
        return Response(_one(request.user, pk))


class PaymentAllocateView(_PaymentView):
    def post(self, request, pk):
        payments.may_allocate(request.user, request=request._request)
        serializer = AllocatePaymentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        payments.allocate(
            request.user, pk, invoice=data["invoice"], amount_minor=data["amount_minor"], request=request._request
        )
        return Response(_one(request.user, pk), status=status.HTTP_201_CREATED)


class AllocationCancelView(_PaymentView):
    def post(self, request, pk):
        payments.may_cancel_allocation(request.user, request=request._request)
        serializer = CancelAllocationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        reason = serializer.validated_data["reason"]
        undone = payments.cancel_allocation(request.user, pk, reason=reason, request=request._request)
        return Response(_one(request.user, undone.payment_id), status=status.HTTP_201_CREATED)


class ClientCurrenciesView(APIView):
    """The currencies the client already deals in. A payment in one of them is accepted even when it is hidden in
    Settings now, so the payment form offers these beside the list. Codes only, no amount."""

    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        if not rbac.effective_permissions(request.user).keys() & set(PAYMENT_READERS):
            raise PermissionDenied
        # guard: unscoped-ok: the client named; the caller reads or records every client's payments (scope all)
        client = Client.objects.filter(pk=pk).first()
        if client is None:
            raise NotFound
        return Response({"currencies": books.currencies_of(client)})


class OpenInvoicesView(APIView):
    """The client's invoices with something to pay, for the person who records or links a payment:
    ``?amount_minor=`` and ``?currency=`` put an exact match first. Suggestions only: nothing is linked by it."""

    permission_classes = [IsAuthenticated]

    def get(self, request, pk):
        held = rbac.effective_permissions(request.user)
        if VIEW not in held:
            raise PermissionDenied
        amount, currency = request.query_params.get("amount_minor"), request.query_params.get("currency")
        if amount is not None and (not re.fullmatch(r"[0-9]{1,16}", amount) or not 0 < int(amount) <= MAX_MINOR):
            raise ValidationError({"amount_minor": ["Give a whole number of minor units, above zero."]})
        if currency is not None and not re.fullmatch(CURRENCY, currency):
            raise ValidationError({"currency": ["Give an ISO 4217 currency code."]})
        # guard: unscoped-ok: whether the client named exists; the caller reads every client's invoices (scope all)
        if not Client.objects.filter(pk=pk).exists():
            raise NotFound
        found = allocations.open_invoices(
            request.user,
            VIEW,
            pk,
            sales=BUSINESS in held,
            amount=None if amount is None else int(amount),
            currency=currency,
        )
        return Response({"results": found})
