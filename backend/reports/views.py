"""The Reports section's API, read only (docs/design/reports.md).

| Route | GET | Needs |
| --- | --- | --- |
| ``/api/reports/overview/`` | the Overview page (Screen 75) | ``clients.business_metrics`` at scope all; each other
block also its own page's, else ``{"hidden": true}`` |
| ``/api/reports/money/`` | the Money page (Screen 76) | what the profit and loss needs (``expenses.profit_loss``) |
| ``/api/reports/client-health/`` | the Client health page (Screen 77) | ``HEALTH_NEEDS``, at scope all |
| ``/api/reports/khatwa-ai/`` | the Khatwa AI page (Screen 79) | ``clients.business_metrics`` and the AI Money tab's |
| ``/api/reports/operations/`` | the Operations page (Screen 81) | a server read permission; the deployments and the
alerts in it also theirs, else ``{"hidden": true}`` |
| ``/api/reports/sales/`` | the Sales page (Screen 80) | a CRM read permission; its scope decides the leads |
| ``/api/reports/crm-activity/`` | the CRM activity page (Screen 84) | as the Sales page |

Every report takes ``period`` (``core.periods``; default ``this_month``) and ``client`` (a client's id)."""

from __future__ import annotations

from rest_framework import serializers
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from aireviewer import services as ai
from core.periods import parse_period
from expenses import services as expenses
from fleet.models import Client, Server
from rbac import services as rbac

from . import crm_activity, health, khatwa_ai, money, operations, overview, sales

HEALTH_NEEDS = ("clients.business_metrics", "finance.view")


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


def visible_client(user, params) -> Client | None:
    """As ``chosen_client``, for a reader who may not hold every client: only one of a server they read."""
    if (found := chosen_client(params)) is None:
        return None
    servers = Server.objects.for_user(user, operations.server_key(user))
    if not servers.filter(client=found).exists():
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


class _ReadsHealth(BasePermission):
    def has_permission(self, request, view):
        held = rbac.effective_permissions(request.user)
        return all(held.get(key) == "all" for key in HEALTH_NEEDS)


class _ReadsNumbers(BasePermission):
    def has_permission(self, request, view):
        return rbac.effective_permissions(request.user).get("clients.business_metrics") == "all"


class ClientHealthView(APIView):
    permission_classes = [IsAuthenticated, _ReadsHealth]
    http_method_names = ["get", "head", "options"]

    def get(self, request):
        params = request.query_params
        period = parse_period(params) or parse_period({"period": "this_month"})
        answer = Response(health.report(request.user, period, chosen_client(params)))
        answer["Cache-Control"] = "no-store"
        return answer


class KhatwaAiView(APIView):
    permission_classes = [IsAuthenticated, _ReadsNumbers]
    http_method_names = ["get", "head", "options"]

    def get(self, request):
        ai.may_read_money(request.user)  # refused before the query is read
        params = request.query_params
        period = parse_period(params) or parse_period({"period": "this_month"})
        answer = Response(khatwa_ai.report(request.user, period, chosen_client(params)))
        answer["Cache-Control"] = "no-store"
        return answer


class _ReadsServers(BasePermission):
    def has_permission(self, request, view):
        return operations.server_key(request.user) is not None


class OperationsView(APIView):
    permission_classes = [IsAuthenticated, _ReadsServers]
    http_method_names = ["get", "head", "options"]

    def get(self, request):
        params, user = request.query_params, request.user
        period = parse_period(params) or parse_period({"period": "this_month"})
        answer = Response(operations.report(user, operations.server_key(user), period, visible_client(user, params)))
        answer["Cache-Control"] = "no-store"
        return answer


class OverviewView(APIView):
    permission_classes = [IsAuthenticated, _ReadsNumbers]
    http_method_names = ["get", "head", "options"]

    def get(self, request):
        params = request.query_params
        period = parse_period(params) or parse_period({"period": "this_month"})
        answer = Response(overview.report(request.user, period, chosen_client(params)))
        answer["Cache-Control"] = "no-store"
        return answer


class _ReadsLeads(BasePermission):
    def has_permission(self, request, view):
        return sales.crm_key(request.user) is not None


class SalesView(APIView):
    """A lead is no client, so ``client`` is not read here."""

    permission_classes = [IsAuthenticated, _ReadsLeads]
    http_method_names = ["get", "head", "options"]

    def get(self, request):
        user = request.user
        period = parse_period(request.query_params) or parse_period({"period": "this_month"})
        answer = Response(sales.report(user, sales.crm_key(user), period))
        answer["Cache-Control"] = "no-store"
        return answer


class CrmActivityView(SalesView):
    def get(self, request):
        user = request.user
        period = parse_period(request.query_params) or parse_period({"period": "this_month"})
        answer = Response(crm_activity.report(user, sales.crm_key(user), period))
        answer["Cache-Control"] = "no-store"
        return answer
