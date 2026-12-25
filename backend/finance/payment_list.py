"""``GET /api/finance/payments/``: payments over all clients, newest day first (Finance > Payments). Read only.

A row is the per-client list's (``payment_views``), read with the same permissions. Reversed payments, refunds and
reversals stay in the list and are marked: ``reversed_by`` names the reversal of a reversed row, ``kind`` says
``refund`` or ``reversal``. A refund names no payment, so the payment it returns is not marked.

Filters, all optional and combined: ``client`` (id), ``period`` (``core.periods``, on ``received_on``; default:
everything), ``kind`` (one or more, separated by commas: ``payment,refund`` leaves out the reversal rows), ``method``,
``purpose`` and ``service`` (each as it counts now; ``none``: not said), ``search`` (part of the client's name).
``offset`` pages by ``PAGE`` rows; ``more`` says whether rows follow and ``total`` counts every row the filters keep.
``total`` is a number of rows, never an amount.
"""

from __future__ import annotations

from rest_framework.response import Response

from core.periods import parse_period

from . import list_params
from .list_params import NONE, PAGE
from .models import Payment, Service
from .payment_views import _data, _hidden, _PaymentView, _readable


class PaymentListView(_PaymentView):
    http_method_names = ["get", "head", "options"]

    def get(self, request):
        params = request.query_params
        rows = _readable(request.user)
        if (client := list_params.client_id(params)) is not None:
            rows = rows.filter(client_id=client)
        if kinds := list_params.choices(params, "kind", Payment.Kind.values):
            rows = rows.filter(kind__in=kinds)
        if method := list_params.choice(params, "method", Payment.Method.values):
            rows = rows.filter(method=method)
        if wanted := list_params.choice(params, "purpose", [*Payment.Purpose.values, NONE]):
            rows = rows.filter(purpose_now="" if wanted == NONE else wanted)
        if service := list_params.choice(params, "service", [*Service.values, NONE]):
            rows = rows.filter(service="" if service == NONE else service)
        if name := list_params.search(params):
            rows = rows.filter(client__name__icontains=name)
        if (period := parse_period(params)) is not None:
            if period.first is not None:
                rows = rows.filter(received_on__gte=period.first)
            rows = rows.filter(received_on__lte=period.last)
        offset = list_params.offset(params)
        found = list(rows.order_by("-received_on", "-recorded_at", "id")[offset : offset + PAGE + 1])
        shown = found[:PAGE]
        hidden = _hidden(request.user, shown)
        return Response(
            {"results": [_data(row, hidden) for row in shown], "more": len(found) > PAGE, "total": rows.count()}
        )
