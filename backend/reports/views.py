"""The Reports section's API, read only (docs/design/reports.md).

| Route | GET | Needs |
| --- | --- | --- |
| ``/api/reports/money/`` | the Money page (Screen 76) | what the profit and loss needs (``expenses.profit_loss``) |

Every report takes ``period`` (``core.periods``; default ``this_month``) and ``client`` (a client's id)."""

from __future__ import annotations

from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from core.periods import parse_period
from expenses import services as expenses
from fleet.models import Client

from . import money


def chosen_client(params) -> Client | None:
    """The client the report is narrowed to. The caller holds the report's permissions already, at scope all."""
    if not (text := params.get("client")):
        return None
    try:
        pk = serializers.UUIDField().to_internal_value(text)
    except serializers.ValidationError:
        pk = None
    # guard: unscoped-ok: one client by id, for a reader of every client's money
    found = Client.objects.filter(pk=pk).first() if pk else None
    if found is None:
        raise ValidationError({"client": ["No such client."]})
    return found


class MoneyView(APIView):
    permission_classes = [IsAuthenticated]
    http_method_names = ["get", "head", "options"]

    def get(self, request):
        key = expenses.may_read_profit_and_loss(request.user)  # refused before the query is read
        period = parse_period(request.query_params) or parse_period({"period": "this_month"})
        answer = Response(money.report(request.user, key, period, chosen_client(request.query_params)))
        answer["Cache-Control"] = "no-store"
        return answer
