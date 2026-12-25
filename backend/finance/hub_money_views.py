"""``GET /api/finance/clients/<id>/hub-money/`` (``finance.hub_money``): the client hub's balance and revenue share.

``finance.view`` at scope ``all`` for the endpoint and the balance (it shows contract values and payments, which that
permission reads). The revenue share is the client's sales: it also needs ``sales.view`` and
``clients.business_metrics``, else the answer says only ``{"amounts": "hidden"}``. Read only.
"""

from __future__ import annotations

from rest_framework.exceptions import NotFound
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from fleet.models import Client
from rbac import services as rbac

from . import hub_money
from .models import SALES_VIEW, VIEW

BUSINESS = "clients.business_metrics"


class HoldsView(BasePermission):
    def has_permission(self, request, view):
        # "all" only: a client has no owner, so a narrower grant covers no client
        return rbac.effective_permissions(request.user).get(VIEW) == "all"


def sees_sales(user) -> bool:
    """Whether the caller reads every client's sales figures and what is worked out from them."""
    held = rbac.effective_permissions(user)
    return all(held.get(key) == "all" for key in (VIEW, SALES_VIEW, BUSINESS))


class HubMoneyView(APIView):
    http_method_names = ["get", "head", "options"]

    def get_permissions(self):
        return [IsAuthenticated(), HoldsView()]

    def get(self, request, pk):
        # guard: unscoped-ok: whether the client named exists; the caller reads every client's contracts (scope all)
        if not Client.objects.filter(pk=pk).exists():
            raise NotFound
        if sees_sales(request.user):
            share = {"amounts": "shown", **hub_money.revenue_share(request.user, pk)}
        else:
            share = {"amounts": "hidden"}
        balance = hub_money.balance(request.user, pk)
        return Response({"balance": balance, "balance_notes": hub_money.balance_notes(balance), "revenue_share": share})
