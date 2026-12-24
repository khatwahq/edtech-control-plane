"""Payments API, PR F4 (design/finance.md §1.3, §7, §9.3). No screen uses it yet (F7).

| Route | GET | POST |
| --- | --- | --- |
| ``/api/finance/clients/<id>/payments/`` | the client's payments, refunds and reversals | a payment or a refund |
| ``/api/finance/payments/<id>/`` | one payment | |
| ``/api/finance/payments/<id>/reverse/`` | | its reversal, once |
| ``/api/finance/payments/<id>/service/`` | | which service it is for (a correction; the row never changes) |
| ``/api/finance/payments/<id>/purpose/`` | | what it is for (the same) |

Reading needs ``finance.view`` or ``finance.record_payment``, through ``for_user``; ``finance.view`` sees a payment's
amount (§7.1 lists payments among what it reads; no payment is a client's sales figure). Writing needs
``finance.record_payment`` and a fresh step-up (``finance.payment``). Each write view checks the permission first,
before it reads the request or looks anything up (a refused caller gets 403, audited, never a 400 or a 404). No
balance or credit is computed (F5).
"""

from __future__ import annotations

from rest_framework import status
from rest_framework.exceptions import NotFound
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from fleet.models import Client
from rbac import services as rbac

from . import payments
from .models import PAYMENT_READERS, Payment
from .payment_service import with_service
from .serializers import (
    PaymentPurposeSerializer,
    PaymentServiceSerializer,
    RecordPaymentSerializer,
    ReversePaymentSerializer,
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
    return with_service(Payment.objects.for_user(user, _reader(user))).select_related("client", "reversed_by")


def _reversed_by(row: Payment) -> str | None:
    try:
        return str(row.reversed_by.pk)
    except Payment.DoesNotExist:
        return None


def _data(row: Payment) -> dict:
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
    }


def _one(user, pk) -> dict:
    row = _readable(user).filter(pk=pk).first()
    if row is None:
        raise NotFound
    return _data(row)


class _PaymentView(APIView):
    def get_permissions(self):
        return [IsAuthenticated(), _HoldsPaymentReader()]


class ClientPaymentsView(_PaymentView):
    def get(self, request, pk):
        # guard: unscoped-ok: whether the client named exists; the caller reads every client's payments (scope all)
        if not Client.objects.filter(pk=pk).exists():
            raise NotFound
        rows = list(_readable(request.user).filter(client_id=pk).order_by("-received_on", "-recorded_at")[: PAGE + 1])
        return Response({"results": [_data(row) for row in rows[:PAGE]], "more": len(rows) > PAGE})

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
