"""Server cost reads, PR F3 (design/finance.md §1.6). Read-only: no route writes a cost here (the server's cost is
written by ``POST /api/servers/<id>/cost/``, ``servers.costs``), and no screen uses them yet.

| Route | GET |
| --- | --- |
| ``/api/finance/servers/<id>/cost-history/`` | the server's cost changes, oldest first |
| ``/api/finance/cost-months/?month=YYYY-MM`` | the month's ``ServerCostMonth`` rows (``server``, ``client``: ids) |

Who may read them, as a server's cost is read today: a holder of ``finance.view`` (scope all: every server), or a
holder of ``servers.costs`` for the servers they can see with a server read permission (``servers.costs`` alone
reads no server, as on the server pages). Anyone else: 403. These are what the servers cost Khatwa, never a client's
sales or business numbers (decision 33): nothing here reads them.
"""

from __future__ import annotations

import uuid

from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from fleet.models import SERVER_READERS, Server, ServerCostChange
from rbac import services as rbac

from .models import VIEW, ServerCostMonth
from .server_costs import exponent, parse_month

COSTS = "servers.costs"


class _HoldsCostReader(BasePermission):
    def has_permission(self, request, view):
        held = rbac.effective_permissions(request.user)
        return VIEW in held or COSTS in held


class _CostView(APIView):
    def get_permissions(self):
        return [IsAuthenticated(), _HoldsCostReader()]


def _scope(user):
    """``(key, servers)``: the permission the rows are read with, and the servers whose cost the reader may see."""
    held = rbac.effective_permissions(user)
    if VIEW in held:
        # guard: unscoped-ok: finance.view (scope all) reads every server's cost; the rows go through for_user below
        return VIEW, Server.objects.all()
    reader = next((key for key in SERVER_READERS if key in held), None)
    if reader is None:  # servers.costs alone reads no server, as on the server pages
        return COSTS, Server.objects.none()  # guard: unscoped-ok: an empty queryset, no row is read
    return COSTS, Server.objects.for_user(user, reader)


def _uuid(params, name: str) -> str | None:
    value = params.get(name)
    if value in (None, ""):
        return None
    try:
        return str(uuid.UUID(value))
    except ValueError:
        raise ValidationError({name: ["Give an id."]}) from None


class ServerCostHistoryView(_CostView):
    def get(self, request, pk):
        key, servers = _scope(request.user)
        server = servers.filter(pk=pk).values("pk", "label").first()
        if server is None:
            raise NotFound
        rows = ServerCostChange.objects.for_user(request.user, key).filter(server_id=server["pk"]).order_by("sequence")
        return Response(
            {
                "server": {"id": str(server["pk"]), "label": server["label"]},
                "results": [
                    {
                        "sequence": row.sequence,
                        "effective_on": row.effective_on,
                        "amount": str(row.amount) if row.amount is not None else None,
                        "currency": row.currency,
                        "period": row.period,
                        "provider": row.provider,
                        "plan": row.plan,
                        "changed_by": str(row.changed_by_id) if row.changed_by_id else None,
                        "recorded_at": row.created_at,
                    }
                    for row in rows
                ],
            }
        )


class CostMonthsView(_CostView):
    def get(self, request):
        params = request.query_params
        try:
            month = parse_month(params.get("month", ""))
        except ValueError:
            raise ValidationError({"month": ["Give a month, YYYY-MM."]}) from None
        key, servers = _scope(request.user)
        rows = ServerCostMonth.objects.for_user(request.user, key).filter(month=month, server__in=servers)
        if server := _uuid(params, "server"):
            rows = rows.filter(server_id=server)
        if client := _uuid(params, "client"):
            rows = rows.filter(client_id=client)
        rows = rows.select_related("server", "client").order_by("server__label", "currency")
        return Response(
            {
                "month": f"{month:%Y-%m}",
                "results": [
                    {
                        "server": {"id": str(row.server_id), "label": row.server.label},
                        "client": {"id": str(row.client_id), "name": row.client.name} if row.client_id else None,
                        "provider": row.provider,
                        "plan": row.plan,
                        "amount_minor": row.amount_minor,
                        "currency": row.currency,
                        "exponent": exponent(row.currency),
                        "days_counted": row.days_counted,
                        "computed_at": row.created_at,
                    }
                    for row in rows
                ],
            }
        )
