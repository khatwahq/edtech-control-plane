"""Service charges API (design/finance.md §4.6).

| Route | GET | POST |
| --- | --- | --- |
| ``/api/finance/clients/<id>/charges/`` | the client's charges, newest first, each with its state | |
| ``/api/finance/charges/<id>/reverse/`` | | its reversal, once |

Reading needs ``finance.view`` (or ``finance.manage``), through ``for_user``. Reversing needs ``finance.manage`` and a
fresh step-up (``finance.invoice``), checked before the request is read or anything looked up. No route records a
charge: another app does, once it has approved a purchase (``finance.charges.record``).
"""

from __future__ import annotations

from rest_framework import status
from rest_framework.exceptions import NotFound
from rest_framework.response import Response

from fleet.models import Client

from . import charges
from .invoice_views import _reader, _valid, _View
from .serializers import ReverseChargeSerializer

PAGE = 200


class ClientChargesView(_View):
    def get(self, request, pk):
        # guard: unscoped-ok: the client named; the caller reads every client's charges (finance.view, scope all)
        client = Client.objects.filter(pk=pk).first()
        if client is None:
            raise NotFound
        results, more = charges.listed(request.user, _reader(request.user), client, PAGE)
        return Response({"results": results, "more": more})


class ChargeReverseView(_View):
    def post(self, request, pk):
        charges.may_reverse(request.user, request=request._request)
        data = _valid(ReverseChargeSerializer, request)
        charges.reverse(request.user, pk, reason=data["reason"], request=request._request)
        return Response(charges.one(request.user, _reader(request.user), pk), status=status.HTTP_201_CREATED)
