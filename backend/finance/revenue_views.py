"""The revenue dashboard and the monthly exchange rates, PR F8 (design/finance.md §6, §1.7, §7).

| Route | GET | POST |
| --- | --- | --- |
| ``/api/finance/revenue/`` | per client and month, the last 12 closed months or ``?period=`` (``finance.revenue``) | |
| ``/api/finance/fx-rates/`` | the rates, newest first (``?month=YYYY-MM``) | a month's rate (``finance.manage``) |

**The dashboard** needs ``finance.revenue`` **and** ``clients.business_metrics``: anyone else gets 403 before
anything is read. Cost, margin and the per-provider cost also need ``servers.costs``; without it the answer has no
such field at all (``finance.revenue``'s docstring has the rules). Nothing leaves the page (§6.4): no export, no file.

**Rates** are read with ``finance.view`` or ``finance.manage``, and entered with ``finance.manage`` and a fresh step-up
(``finance.fx``), checked first, before the request is read (a refused caller gets 403, audited, never a 400). Rows
are never changed or deleted: a new rate for the same month and pair replaces the old one (``finance.fx``).
"""

from __future__ import annotations

from rest_framework import status
from rest_framework.exceptions import ValidationError
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from core.currencies import in_the_books
from core.periods import parse_period
from rbac import services as rbac

from . import fx, revenue
from .models import READERS, FxRate
from .serializers import FxRateInput
from .server_costs import parse_month

PAGE = 500


class RevenueView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        revenue.may_read(request.user)  # refused before the request is read
        return Response(revenue.dashboard(request.user, period=parse_period(request.query_params)))


class _HoldsRateReader(BasePermission):
    def has_permission(self, request, view):
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            return True  # a write: the service's first check decides, and audits a refusal
        held = rbac.effective_permissions(request.user)
        return any(key in held for key in READERS)


def _reader(user) -> str:
    held = rbac.effective_permissions(user)
    return next((key for key in READERS if key in held), READERS[0])


def _data(row: FxRate, current: bool) -> dict:
    return {
        "id": str(row.pk),
        "month": f"{row.month:%Y-%m}",
        "from_currency": row.from_currency,
        "to_currency": row.to_currency,
        "rate": format(row.rate.normalize(), "f"),
        "source_note": row.source_note,
        "entered_by": {"id": str(row.entered_by_id), "name": getattr(row.entered_by, "name", "")},
        "entered_at": row.created_at,
        "current": current,
    }


class FxRatesView(APIView):
    def get_permissions(self):
        return [IsAuthenticated(), _HoldsRateReader()]

    def get(self, request):
        rows = FxRate.objects.for_user(request.user, _reader(request.user)).select_related("entered_by")
        if month := request.query_params.get("month"):
            try:
                rows = rows.filter(month=parse_month(month))
            except ValueError:
                raise ValidationError({"month": ["Give a month, YYYY-MM."]}) from None
        rows = list(rows.order_by("-month", "from_currency", "to_currency", "-created_at", "-id")[: PAGE + 1])
        seen: set = set()
        results = []
        for row in rows[:PAGE]:
            key = (row.month, row.from_currency, row.to_currency)
            results.append(_data(row, key not in seen))
            seen.add(key)
        in_use = sorted(in_the_books())  # what a first rate may be for, also when it is hidden in Settings now
        return Response({"results": results, "more": len(rows) > PAGE, "currencies_in_use": in_use})

    def post(self, request):
        fx.may_enter(request.user, request=request._request)
        serializer = FxRateInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        extra = {"replaces": data["replaces"]} if "replaces" in data else {}
        row = fx.set_rate(
            request.user,
            month=data["month"],
            from_currency=data["from_currency"],
            to_currency=data["to_currency"],
            rate=data["rate"],
            source_note=data.get("source_note", ""),
            request=request._request,
            **extra,
        )
        row = FxRate.objects.for_user(request.user, _reader(request.user)).select_related("entered_by").get(pk=row.pk)
        return Response(_data(row, True), status=status.HTTP_201_CREATED)
