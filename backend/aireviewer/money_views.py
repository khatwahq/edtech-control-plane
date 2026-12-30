"""The Money tab of the Khatwa AI screen (decision 57; ``aireviewer.money`` has the rules).

| Route (under ``/api/ai-reviewer/``) | Method | Needs |
| --- | --- | --- |
| ``money/`` | GET (``?period=``, ``core.periods``; default this month) | ``aireviewer.view``, ``aireviewer.costs`` |
| ``settings/`` | GET | ``aireviewer.view`` and ``aireviewer.costs`` or ``aireviewer.manage`` |
| ``settings/`` | PATCH | ``aireviewer.manage``, step-up ``aireviewer.tenant`` |
"""

from __future__ import annotations

from rest_framework import serializers
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from core.periods import parse_period

from . import money, services
from .serializers import MAX_MINUTES, MAX_PRICE_MICRO, Closed, WholeNumber, pack_price, plan_price
from .views import COST_CURRENCY, COST_EXPONENT, _valid


class SettingsSerializer(Closed):
    version = WholeNumber(min_value=0)
    break_even_minutes = WholeNumber(min_value=1, max_value=MAX_MINUTES, required=False)
    server_month_micro = WholeNumber(min_value=0, max_value=MAX_PRICE_MICRO, required=False, allow_null=True)
    standard_price_micro = plan_price(required=False)
    standard_minutes = WholeNumber(min_value=1, max_value=MAX_MINUTES, required=False)
    default_pack_price_micro = pack_price(required=False)
    default_pack_minutes = WholeNumber(min_value=1, max_value=MAX_MINUTES, required=False)
    starts_on = serializers.DateField(required=False)


class MoneyView(APIView):
    permission_classes = [IsAuthenticated]  # and the service's own check, before anything is read

    def get(self, request):
        money.may_read(request.user)
        period = parse_period(request.query_params) or parse_period({"period": "this_month"})
        head = {"enabled": services.enabled(), "currency": COST_CURRENCY, "exponent": COST_EXPONENT}
        if not head["enabled"]:
            unknown = ("period", "unlinked", "totals", "cost_per_assessment_micro", "seconds_per_assessment", "gpu")
            unknown += ("teacher_recordings",)
            empty = {"costs_available": False, "clients": [], "incomplete": [], **dict.fromkeys(unknown)}
            return Response({**head, **empty})
        report = money.report(request.user, period)
        clients = [
            {"client": {"id": str(client.pk), "name": client.name, "slug": client.slug}, **row}
            for client, row in report["clients"]
        ]
        return Response({**head, **report, "clients": clients})


class SettingsView(APIView):
    permission_classes = [IsAuthenticated]  # and the service's own checks

    def get(self, request):
        data = money.read_settings(request.user)
        if not services.enabled():
            return Response({"enabled": False, **dict.fromkeys(data), "version": 0})
        return Response({"enabled": True, **data})

    def patch(self, request):
        money.may_change_settings(request.user, request=request._request)
        values = _valid(SettingsSerializer, request)
        version, starts_on = values.pop("version"), values.pop("starts_on", None)
        data = money.change_settings(
            request.user, version=version, values=values, starts_on=starts_on, request=request._request
        )
        return Response({"enabled": True, **data})
