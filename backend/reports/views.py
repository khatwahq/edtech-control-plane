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

from types import SimpleNamespace

from rest_framework import serializers
from rest_framework.exceptions import APIException, ValidationError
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


def _period(params):
    return parse_period(params) or parse_period({"period": "this_month"})


class ReportView(APIView):
    """One page. ``report`` answers it, and is what the page's file is made from (``library``)."""

    permission_classes = [IsAuthenticated]
    http_method_names = ["get", "head", "options"]

    @staticmethod
    def needs(user) -> None:
        """Refuses a reader who lacks what the permission classes do not say, before the query is read."""

    @classmethod
    def allows(cls, user) -> bool:
        """Whether the page opens for ``user``."""
        asked = SimpleNamespace(user=user)
        try:
            cls.needs(user)
        except APIException:
            return False
        return all(permission().has_permission(asked, None) for permission in cls.permission_classes)

    def report(self, user, params) -> dict:
        raise NotImplementedError

    def get(self, request):
        self.needs(request.user)
        answer = Response(self.report(request.user, request.query_params))
        answer["Cache-Control"] = "no-store"
        return answer


class MoneyView(ReportView):
    needs = staticmethod(expenses.may_read_profit_and_loss)

    def report(self, user, params) -> dict:
        return money.report(user, expenses.may_read_profit_and_loss(user), _period(params), chosen_client(params))


class _ReadsHealth(BasePermission):
    def has_permission(self, request, view):
        held = rbac.effective_permissions(request.user)
        return all(held.get(key) == "all" for key in HEALTH_NEEDS)


class _ReadsNumbers(BasePermission):
    def has_permission(self, request, view):
        return rbac.effective_permissions(request.user).get("clients.business_metrics") == "all"


class ClientHealthView(ReportView):
    permission_classes = [IsAuthenticated, _ReadsHealth]

    def report(self, user, params) -> dict:
        return health.report(user, _period(params), chosen_client(params))


class KhatwaAiView(ReportView):
    permission_classes = [IsAuthenticated, _ReadsNumbers]
    needs = staticmethod(ai.may_read_money)

    def report(self, user, params) -> dict:
        return khatwa_ai.report(user, _period(params), chosen_client(params))


class _ReadsServers(BasePermission):
    def has_permission(self, request, view):
        return operations.server_key(request.user) is not None


class OperationsView(ReportView):
    permission_classes = [IsAuthenticated, _ReadsServers]

    def report(self, user, params) -> dict:
        period = _period(params)
        return operations.report(user, operations.server_key(user), period, visible_client(user, params))


class OverviewView(ReportView):
    permission_classes = [IsAuthenticated, _ReadsNumbers]

    def report(self, user, params) -> dict:
        return overview.report(user, _period(params), chosen_client(params))


class _ReadsLeads(BasePermission):
    def has_permission(self, request, view):
        return sales.crm_key(request.user) is not None


class SalesView(ReportView):
    """A lead is no client, so ``client`` is not read here."""

    permission_classes = [IsAuthenticated, _ReadsLeads]

    def report(self, user, params) -> dict:
        return sales.report(user, sales.crm_key(user), _period(params))


class CrmActivityView(SalesView):
    def report(self, user, params) -> dict:
        return crm_activity.report(user, sales.crm_key(user), _period(params))
