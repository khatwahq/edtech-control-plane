"""An expense's receipts (``/api/finance/expenses/<id>/receipts/``). The list is part of every expense read.

| Route | GET | POST |
| --- | --- | --- |
| ``receipts/`` | | add one (multipart, the one field ``file``) |
| ``receipts/<id>/`` | the file, always as a download | |
| ``receipts/<id>/withdraw/`` | | mark it withdrawn, with a reason |

The file is never shown in the page: it is an attachment under a name the panel makes, not sniffed, not stored by the
browser or a proxy, and sandboxed. The proxies in front let a body of 6 MB reach the first route
only (deploy/edge, deploy/nginx; docs/SECURITY_AND_PERMISSIONS.md §6.2ze)."""

from __future__ import annotations

from django.http import HttpResponse
from rest_framework import status
from rest_framework.exceptions import NotFound
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response

from . import receipts
from .exceptions import Invalid
from .models import RECEIPT_MAX_BYTES, ExpenseReceipt, ExpenseReceiptWithdrawal
from .serializers import ReverseInput
from .views import ExpensesView, reader

# what ``receipt_data`` reads beside the receipt, for ``select_related``
RECEIPT_PEOPLE = ("added_by", "withdrawal__withdrawn_by")


def receipt_data(row: ExpenseReceipt) -> dict:
    try:
        withdrawal = row.withdrawal
    except ExpenseReceiptWithdrawal.DoesNotExist:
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


def _one(user, pk, receipt_id) -> Response:
    rows = ExpenseReceipt.objects.for_user(user, reader(user)).select_related(*RECEIPT_PEOPLE).defer("content")
    return Response(receipt_data(rows.get(expense_id=pk, pk=receipt_id)), status=status.HTTP_201_CREATED)


class ReceiptsView(ExpensesView):
    parser_classes = [MultiPartParser]

    def post(self, request, pk):
        receipts.may_add(request.user, request=request._request)
        files = request.FILES.getlist("file")
        if len(files) != 1 or set(request.data) != {"file"}:
            raise Invalid("Send one file, in the field file, and nothing else.", "file_required")
        upload = files[0]
        if upload.size > RECEIPT_MAX_BYTES:  # before it is read into memory
            raise Invalid("This file is too big. A receipt can be up to 5 MB.", "receipt_too_big")
        row = receipts.add(
            request.user,
            pk,
            data=upload.read(),
            name=upload.name or "",
            declared=upload.content_type or "",
            request=request._request,
        )
        return _one(request.user, pk, row.pk)


class ReceiptView(ExpensesView):
    def get(self, request, pk, receipt_id):
        rows = ExpenseReceipt.objects.for_user(request.user, reader(request.user))
        row = rows.filter(expense_id=pk, pk=receipt_id).first()
        if row is None:
            raise NotFound
        response = HttpResponse(bytes(row.content), content_type=receipts.CONTENT_TYPES[row.file_type])
        name = f"expense-{row.expense_id.hex[:8]}-receipt-{row.pk.hex[:8]}.{row.file_type}"
        response["Content-Disposition"] = f'attachment; filename="{name}"'
        response["X-Content-Type-Options"] = "nosniff"
        response["Cache-Control"] = "no-store"
        response["Content-Security-Policy"] = "sandbox; default-src 'none'; frame-ancestors 'none'"
        response["Cross-Origin-Resource-Policy"] = "same-origin"
        response["X-Content-SHA256"] = row.sha256
        return response


class ReceiptWithdrawView(ExpensesView):
    def post(self, request, pk, receipt_id):
        receipts.may_withdraw(request.user, request=request._request)
        serializer = ReverseInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        reason = serializer.validated_data["reason"]
        receipts.withdraw(request.user, pk, receipt_id, reason=reason, request=request._request)
        return _one(request.user, pk, receipt_id)
