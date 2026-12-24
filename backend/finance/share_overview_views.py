"""The Finance page's cards and its Revenue tab (``finance.share_overview``). Read only.

| Route | GET |
| --- | --- |
| ``/api/finance/overview/`` | what was collected this month, and our share of the clients' sales this month |
| ``/api/finance/revenue-share/`` | ``?month=YYYY-MM`` (default: the current one) per client, and the last 12 months |

Sales figures follow the client hub's rule (``hub_money_views``): ``finance.view``, ``sales.view`` and
``clients.business_metrics``, all at scope ``all``, else ``{"amounts": "hidden"}`` and nothing is read. The cards also
open for ``finance.record_payment``, which reads payments: that caller gets the collected card only. Due and overdue
amounts are not here: they come with the link between payments and invoices.
"""

from __future__ import annotations

from rest_framework.exceptions import ValidationError
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from rbac import services as rbac

from . import share_overview
from .hub_money_views import HoldsView, sees_sales
from .models import PAYMENT_READERS
from .server_costs import cairo_today, parse_month

HIDDEN = {"amounts": "hidden"}


def _payment_key(user) -> str | None:
    held = rbac.effective_permissions(user)
    return next((key for key in PAYMENT_READERS if held.get(key) == "all"), None)


class _ReadsPayments(BasePermission):
    def has_permission(self, request, view):
        return _payment_key(request.user) is not None


class FinanceOverviewView(APIView):
    http_method_names = ["get", "head", "options"]

    def get_permissions(self):
        return [IsAuthenticated(), _ReadsPayments()]

    def get(self, request):
        share = HIDDEN
        if sees_sales(request.user):
            share = {"amounts": "shown", **share_overview.share_this_month(request.user)}
        found = share_overview.collected(request.user, _payment_key(request.user))
        return Response({"collected": found, "revenue_share": share})


class RevenueShareView(APIView):
    http_method_names = ["get", "head", "options"]

    def get_permissions(self):
        return [IsAuthenticated(), HoldsView()]

    def get(self, request):
        if not sees_sales(request.user):
            return Response(HIDDEN)
        current = cairo_today().replace(day=1)
        month = current
        if (asked := request.query_params.get("month")) is not None:
            try:
                month = parse_month(asked)
            except ValueError:
                raise ValidationError({"month": ["Give a month, YYYY-MM."]}) from None
            if month > current:
                raise ValidationError({"month": ["This month has not started yet."]})
        return Response({"amounts": "shown", **share_overview.month_view(request.user, month)})
