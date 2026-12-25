"""Issued invoices corrected after invoicing (design/finance.md §2.4; ``finance.corrections``).

| Route | GET | POST |
| --- | --- | --- |
| ``/api/finance/corrections/`` | each invoice's newest correction (``?state=&client=&offset=``) | |
| ``/api/finance/invoices/<id>/correction/close/`` | | settle or dismiss it |

``state``: ``open`` (when not given), ``settled``, ``dismissed`` or ``cleared``. Reading needs ``finance.view`` (or
``finance.manage``), through ``for_user``; every figure also needs ``clients.business_metrics``. Closing needs
``finance.manage`` and ``clients.business_metrics``, checked before the request is read or anything looked up, and a
fresh step-up (``finance.invoice``). Its answer is the invoice, as ``/api/finance/invoices/<id>/`` gives it."""

from __future__ import annotations

from rest_framework.response import Response

from rbac import services as rbac

from . import corrections, list_params
from .exceptions import StaleVersion
from .invoice_views import BUSINESS, _one, _reader, _valid, _View
from .list_params import PAGE
from .models import InvoiceCorrection
from .serializers import CloseCorrectionSerializer


def _row(row: InvoiceCorrection, sales: bool) -> dict:
    invoice = row.invoice
    return {
        "client": {"id": str(invoice.client_id), "name": invoice.client.name, "slug": invoice.client.slug},
        "invoice": {"id": str(invoice.pk), "number": invoice.number, "status": invoice.status},
        "period": f"{invoice.period:%Y-%m}",
        **corrections.data(row, sales),
    }


class CorrectionListView(_View):
    def get(self, request):
        params = request.query_params
        state = list_params.choice(params, "state", corrections.STATES) or corrections.OPEN
        rows = corrections.in_state(corrections.readable(request.user, _reader(request.user)), state)
        if (client := list_params.client_id(params)) is not None:
            rows = rows.filter(invoice__client_id=client)
        at = list_params.offset(params)
        page = list(rows.order_by("-since", "id")[at : at + PAGE + 1])
        sales = BUSINESS in rbac.effective_permissions(request.user)
        return Response({"results": [_row(row, sales) for row in page[:PAGE]], "more": len(page) > PAGE})


class CorrectionCloseView(_View):
    def post(self, request, pk):
        corrections.may_close(request.user, request=request._request)
        data = _valid(CloseCorrectionSerializer, request)
        try:
            corrections.close(
                request.user,
                pk,
                outcome=data["outcome"],
                version=data.get("version"),
                credit_note=data.get("credit_note"),
                adjustment=data.get("adjustment"),
                reason=data.get("reason"),
                request=request._request,
            )
        except StaleVersion as exc:
            exc.extra = {"version": corrections.version_of(pk)}
            raise
        return Response(_one(request.user, pk))
