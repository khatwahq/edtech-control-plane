"""The providers' wallets (the rules are in ``aireviewer.wallets``).

| Route (under ``/api/ai-reviewer/``) | Method | Needs |
| --- | --- | --- |
| ``wallets/`` | GET: every provider's spend, the prepaid ones' wallets | ``aireviewer.view`` + ``aireviewer.costs`` |
| ``wallets/<id>/entries/`` | GET: top-ups and reconciles, newest first | the same |
| ``wallets/<id>/topups/`` | POST | ``aireviewer.manage`` + ``finance.expenses.manage``, step-up ``finance.expenses`` |
| ``wallets/<id>/reconcile/`` | POST ``{balance_micro, version}`` | ``aireviewer.manage``, step-up |

Balances and spend are whole micro US dollars; what was paid for a top-up is minor units of its currency.
"""

from __future__ import annotations

from rest_framework import serializers, status
from rest_framework.response import Response

from . import services, wallets
from .serializers import Closed, WholeNumber, YesNo
from .views import _valid, _View

MAX_BALANCE_MICRO = 10**12  # a million US dollars: a typing guard


class TopUpSerializer(Closed):
    version = WholeNumber(min_value=0, max_value=2**31 - 2, required=False)
    paid_on = serializers.DateField()
    vendor = serializers.UUIDField()
    amount_minor = WholeNumber(min_value=1)
    currency = serializers.CharField(max_length=3)
    credit_micro = WholeNumber(min_value=1, max_value=MAX_BALANCE_MICRO, required=False, allow_null=True)
    category = serializers.UUIDField(required=False, allow_null=True)
    fx_rate = serializers.CharField(max_length=21, required=False, allow_null=True)
    fx_currency = serializers.CharField(max_length=3, required=False, allow_blank=True)
    paid_from = serializers.CharField(max_length=200, required=False, allow_blank=True)
    note = serializers.CharField(max_length=2000, required=False, allow_blank=True)
    in_balance = YesNo(required=False, allow_null=True)


class ReconcileSerializer(Closed):
    balance_micro = WholeNumber(min_value=0, max_value=MAX_BALANCE_MICRO)
    version = WholeNumber(min_value=0, max_value=2**31 - 2, required=False)


class WalletListView(_View):
    def get(self, request):
        if not services.enabled():
            services._require(request.user, wallets.COSTS)
            return Response({"enabled": False, "providers": []})
        return Response(wallets.overview(request.user))


class WalletEntriesView(_View):
    def get(self, request, provider):
        return Response(wallets.history(request.user, provider))


class TopUpView(_View):
    def post(self, request, provider):
        wallets.may_top_up(request.user, request=request._request)
        values = {"version": None, **_valid(TopUpSerializer, request)}
        entry = wallets.top_up(request.user, provider, **values, request=request._request)
        return Response(wallets.entry_data(entry), status=status.HTTP_201_CREATED)


class ReconcileView(_View):
    def post(self, request, provider):
        wallets.may_reconcile(request.user, request=request._request)
        values = {"version": None, **_valid(ReconcileSerializer, request)}
        entry = wallets.reconcile(request.user, provider, **values, request=request._request)
        return Response(wallets.entry_data(entry), status=status.HTTP_201_CREATED)
