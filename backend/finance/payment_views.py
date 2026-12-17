"""Payments API, PR F4 (design/finance.md §1.3, §7, §9.3). No screen uses it yet (F7).

| Route | GET | POST |
| --- | --- | --- |
| ``/api/finance/clients/<id>/payments/`` | the client's payments, refunds and reversals | a payment or a refund |
| ``/api/finance/payments/<id>/`` | one payment | |
| ``/api/finance/payments/<id>/reverse/`` | | its reversal, once |

Reading needs ``finance.view`` or ``finance.record_payment``, through ``for_user``; ``finance.view`` sees a payment's
amount (§7.1 lists payments among what it reads; no payment is a client's sales figure). Writing needs
``finance.record_payment`` and a fresh step-up (``finance.payment``). Each write view checks the permission first,
before it reads the request or looks anything up (a refused caller gets 403, audited, never a 400 or a 404). No
balance or credit is computed (F5).

Which invoice a payment pays (PR F4b, ``finance.payment_links``): the answer carries ``link`` (the invoice it pays, or
null) and ``suggested_invoice`` (for a payment received that is not reversed and not linked: the client's oldest issued
invoice, by due date then number, in its currency, that still owes something and that the reader may link to; the
outstanding sum is null when the invoice's total is hidden from the reader). ``POST .../link/`` ``{invoice}`` and
``POST .../unlink/`` ``{reason}`` need ``finance.record_payment`` (and the right to read invoices) and a fresh
step-up (``finance.payment``); ``GET .../invoice-options/`` lists every invoice it may be linked to.
"""

from __future__ import annotations

from django.db.models import Prefetch
from rest_framework import status
from rest_framework.exceptions import NotFound
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from fleet.models import Client
from rbac import services as rbac

from . import payment_links, payments
from .models import PAYMENT_READERS, READERS, Payment, PaymentLink
from .serializers import (
    LinkPaymentSerializer,
    RecordPaymentSerializer,
    ReversePaymentSerializer,
    UnlinkPaymentSerializer,
)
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
                "links",
                queryset=PaymentLink.objects.for_user(user, reader)
                .filter(unlinked_at__isnull=True)
                .select_related("invoice"),
                to_attr="scoped_links",
            )
        )
    )


def _reversed_by(row: Payment) -> str | None:
    try:
        return str(row.reversed_by.pk)
    except Payment.DoesNotExist:
        return None


def _link(row: Payment, may_see_invoices: bool) -> dict | None:
    link = row.scoped_links[0] if row.scoped_links else None
    if link is None:
        return None
    return {
        "id": str(link.pk),
        "invoice": str(link.invoice_id),
        "invoice_number": link.invoice.number if may_see_invoices else None,
        "linked_at": link.linked_at,
    }


def _suggested(row: Payment, options: list[dict]) -> dict | None:
    if row.kind != Payment.Kind.PAYMENT or row.scoped_links or _reversed_by(row) is not None:
        return None
    option = payment_links.suggestion(options, row)
    if option is None:
        return None
    invoice = option["invoice"]
    return {
        "id": str(invoice.pk),
        "number": invoice.number,
        "due_on": invoice.due_on,
        "currency": invoice.currency,
        "outstanding_minor": option["outstanding_minor"],
    }


def _data(row: Payment, options: list[dict], may_see_invoices: bool) -> dict:
    return {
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
        "reversed_by": _reversed_by(row),
        "reason": row.reason,
        "duplicate_confirmed": row.duplicate_confirmed,
        "duplicate_reason": row.duplicate_reason or None,
        "recorded_by": str(row.recorded_by_id),
        "recorded_at": row.recorded_at,
        "link": _link(row, may_see_invoices),
        "suggested_invoice": _suggested(row, options),
    }


def _options(user, client_id) -> tuple[list[dict], bool]:
    """The client's invoices a payment may be linked to (oldest first), and whether the reader may see invoices."""
    permissions = rbac.effective_permissions(user)
    return payment_links.eligible_invoices(user, permissions, client_id), any(key in permissions for key in READERS)


def _one(user, pk) -> dict:
    row = _readable(user).filter(pk=pk).first()
    if row is None:
        raise NotFound
    options, sees = _options(user, row.client_id)
    return _data(row, options, sees)


class _PaymentView(APIView):
    def get_permissions(self):
        return [IsAuthenticated(), _HoldsPaymentReader()]


class ClientPaymentsView(_PaymentView):
    def get(self, request, pk):
        # guard: unscoped-ok: whether the client named exists; the caller reads every client's payments (scope all)
        if not Client.objects.filter(pk=pk).exists():
            raise NotFound
        rows = list(_readable(request.user).filter(client_id=pk).order_by("-received_on", "-recorded_at")[: PAGE + 1])
        options, sees = _options(request.user, pk)
        return Response({"results": [_data(row, options, sees) for row in rows[:PAGE]], "more": len(rows) > PAGE})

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
            amount_minor=data["amount_minor"],
            currency=data["currency"],
            received_on=data["received_on"],
            reference=data.get("reference"),
            note=data.get("note", ""),
            confirm_duplicate=data.get("confirm_duplicate", False),
            duplicate_reason=data.get("duplicate_reason"),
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


class PaymentLinkView(_PaymentView):
    """``POST {invoice}``: this payment pays that invoice (one payment, at most one invoice). Answer: the payment."""

    def post(self, request, pk):
        payment_links.may_link(request.user, request=request._request)
        serializer = LinkPaymentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        payment_links.link(request.user, pk, serializer.validated_data["invoice"], request=request._request)
        return Response(_one(request.user, pk), status=status.HTTP_201_CREATED)


class PaymentUnlinkView(_PaymentView):
    """``POST {reason}``: ends this payment's link (kept, never deleted). The answer is the payment."""

    def post(self, request, pk):
        payment_links.may_unlink(request.user, request=request._request)
        serializer = UnlinkPaymentSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        payment_links.unlink(request.user, pk, reason=serializer.validated_data["reason"], request=request._request)
        return Response(_one(request.user, pk))


class PaymentInvoiceOptionsView(_PaymentView):
    """The invoices this payment may be linked to, oldest first, with ``suggested``. Each says whether it ``fits``
    (the payment is no more than what is still owed) and whether it is ``locked`` (a commission line, and the reader
    lacks the business numbers: no sum is given and the link would be refused)."""

    def get(self, request, pk):
        row = _readable(request.user).filter(pk=pk).first()
        if row is None:
            raise NotFound
        options, _ = _options(request.user, row.client_id)
        open_ = row.kind == Payment.Kind.PAYMENT and not row.scoped_links and _reversed_by(row) is None
        results = [
            {
                "id": str(option["invoice"].pk),
                "number": option["invoice"].number,
                "period": f"{option['invoice'].period:%Y-%m}",
                "due_on": option["invoice"].due_on,
                "status": option["invoice"].status,
                "outstanding_minor": option["outstanding_minor"],
                "locked": option["locked"],
                "fits": None if option["locked"] else row.amount_minor <= option["outstanding"],
            }
            for option in options
            if open_ and option["invoice"].currency == row.currency
        ]
        suggested = payment_links.suggestion(options, row) if open_ else None
        return Response(
            {
                "payment": str(row.pk),
                "suggested": str(suggested["invoice"].pk) if suggested else None,
                "results": results,
            }
        )
