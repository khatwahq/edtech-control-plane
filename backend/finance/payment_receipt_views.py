"""A payment's receipts (``/api/finance/payments/<id>/receipts/``). The list is part of every payment read.

| Route | GET | POST |
| --- | --- | --- |
| ``receipts/`` | | add one (multipart, the one field ``file``) |
| ``receipts/<id>/`` | the file, always as a download | |
| ``receipts/<id>/withdraw/`` | | mark it withdrawn, with a reason |

The same shape, limits, codes and headers as an expense's (``expenses.receipt_views``). Reading needs
``finance.view`` or ``finance.record_payment``, writing ``finance.record_payment`` and a fresh
step-up. The proxies in front let a body of 6 MB reach the first route only (deploy/edge, deploy/nginx)."""

from __future__ import annotations

from django.http import HttpResponse
from rest_framework import status
from rest_framework.exceptions import NotFound
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response

from core import receipt_files

from . import payment_receipts
from .exceptions import Invalid
from .models import PaymentReceipt
from .payment_views import RECEIPT_PEOPLE, _PaymentView, _reader, receipt_data
from .serializers import WithdrawReceiptSerializer


def _one(user, pk, receipt_id) -> Response:
    rows = PaymentReceipt.objects.for_user(user, _reader(user)).select_related(*RECEIPT_PEOPLE).defer("content")
    return Response(receipt_data(rows.get(payment_id=pk, pk=receipt_id)), status=status.HTTP_201_CREATED)


class PaymentReceiptsView(_PaymentView):
    parser_classes = [MultiPartParser]

    def post(self, request, pk):
        payment_receipts.may_add(request.user, request=request._request)
        files = request.FILES.getlist("file")
        if len(files) != 1 or set(request.data) != {"file"}:
            raise Invalid("Send one file, in the field file, and nothing else.", "file_required")
        upload = files[0]
        if upload.size > receipt_files.MAX_BYTES:  # before it is read into memory
            raise Invalid("This file is too big. A receipt can be up to 5 MB.", "receipt_too_big")
        row = payment_receipts.add(
            request.user,
            pk,
            data=upload.read(),
            name=upload.name or "",
            declared=upload.content_type or "",
            request=request._request,
        )
        return _one(request.user, pk, row.pk)


class PaymentReceiptView(_PaymentView):
    def get(self, request, pk, receipt_id):
        rows = PaymentReceipt.objects.for_user(request.user, _reader(request.user))
        row = rows.filter(payment_id=pk, pk=receipt_id).first()
        if row is None:
            raise NotFound
        headers = receipt_files.download_headers(row.sha256)
        response = HttpResponse(
            bytes(row.content), content_type=receipt_files.CONTENT_TYPES[row.file_type], headers=headers
        )
        name = f"payment-{row.payment_id.hex[:8]}-receipt-{row.pk.hex[:8]}.{row.file_type}"
        response["Content-Disposition"] = f'attachment; filename="{name}"'
        return response


class PaymentReceiptWithdrawView(_PaymentView):
    def post(self, request, pk, receipt_id):
        payment_receipts.may_withdraw(request.user, request=request._request)
        serializer = WithdrawReceiptSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        reason = serializer.validated_data["reason"]
        payment_receipts.withdraw(request.user, pk, receipt_id, reason=reason, request=request._request)
        return _one(request.user, pk, receipt_id)
