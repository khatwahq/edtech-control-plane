"""monitoring's endpoints.

| Route | Who |
| --- | --- |
| ``GET /api/servers/<id>/report-tokens/`` | a server reader: key ids and dates of the server's tokens |
| ``POST /api/servers/<id>/report-tokens/issue/`` | ``servers.secrets``, an Owner, a fresh step-up: the token, once |
| ``POST /api/servers/<id>/report-tokens/rotate/`` | the same: the replacement token, once |
| ``POST /api/servers/<id>/report-tokens/revoke/`` | ``servers.secrets`` and a fresh step-up |
| ``GET /api/monitoring/limits/`` | ``monitoring.limits`` or a server reader: each rule, default, fleet value, bounds |
| ``POST /api/monitoring/limits/<key>/`` | ``monitoring.limits``: the fleet value of a rule, on its version |
| ``GET /api/servers/<id>/limits/`` | a server reader: the rules with this server's overrides, rule states and drift |
| ``POST /api/servers/<id>/limits/<key>/`` | ``monitoring.limits`` and a server reader: this server's override |
| ``POST /api/servers/<id>/limits/<key>/clear/`` | the same: remove the override |
| ``GET /api/monitoring/fleet/`` | a server reader: one row per server, worst first, and the stat cards (O4) |
| ``GET /api/servers/<id>/status/`` | a server reader: the system status page's values, tables and badges (O4) |
| ``GET /api/servers/<id>/status/history/`` | a server reader: one tab's chart series for 24 h, 7 or 30 days (O4) |
| ``GET /api/servers/<id>/status/routes/`` | a server reader: the slowest routes, sorted, 10 a page (O4) |
| ``GET /api/provider/instances/`` | ``servers.provider`` and a server reader: the Contabo snapshot (decision 49) |
| ``GET /api/servers/<id>/provider/`` | the same: the server's instance, and its own report's use figures |
| ``POST /api/provider/refresh/`` | the same: ask the worker for a fresh read (202) |
| ``GET /api/business/clients/`` | ``clients.business_metrics``: the clients (id, name, status, last day with numbers) |
| ``GET /api/clients/<id>/business/`` | ``clients.business_metrics`` only: the client's business numbers (O5) |
| ``POST /hooks/report/`` | unauthenticated in the session sense: the report token (``ingest``) |

The status answers (O4) are read-only and carry a server's cost only for a holder of ``servers.costs``. A fleet row
also has ``address``, ``vcpu``, ``ram_mb`` and ``disk_gb``, which every server reader sees in ``/api/servers/`` too, and
``certificate_days_left`` (whole days from the last certificate read; null: unknown, negative: expired).

An answer that carries a new token is ``Cache-Control: no-store``; the token is in no log, audit event or alert.
"""

from __future__ import annotations

import uuid

from django.db.models import Max
from django.http import HttpResponse, JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.permissions import SAFE_METHODS, BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from core.periods import parse_period
from fleet.models import (
    BUSINESS_READERS,
    SERVER_READERS,
    Client,
    Server,
    business_source_missing,
    counted_days,
    in_totals,
)
from rbac import services as rbac

from . import business, ingest, limits, provider, status, tokens
from .exceptions import Invalid
from .models import AlertRule, BusinessDay, ReportToken, ServerHealth, State
from .serializers import ReportTokenSerializer


class _Holds(BasePermission):
    def __init__(self, *keys: str):
        self.keys = keys

    def has_permission(self, request, view):
        held = rbac.effective_permissions(request.user)
        return any(key in held for key in self.keys)


def _reader_key(user) -> str:
    held = rbac.effective_permissions(user)
    return next((key for key in SERVER_READERS if key in held), SERVER_READERS[0])


class _TokenView(APIView):
    write = True

    def get_permissions(self):
        if self.request.method in SAFE_METHODS:
            return [IsAuthenticated(), _Holds(*SERVER_READERS)]
        return [IsAuthenticated(), _Holds(*SERVER_READERS), _Holds(tokens.PERMISSION)]

    def _server(self, request, pk) -> Server:
        key = _reader_key(request.user)
        server = Server.objects.for_user(request.user, key).filter(pk=pk).first()
        if server is None:
            raise NotFound
        return server

    def _tokens(self, request, server) -> list:
        key = _reader_key(request.user)
        rows = ReportToken.objects.for_user(request.user, key).filter(server=server).select_related("replaces")
        return ReportTokenSerializer(rows.order_by("-created_at", "id")[:20], many=True).data


class TokenListView(_TokenView):
    def get(self, request, pk):
        server = self._server(request, pk)
        return Response({"results": self._tokens(request, server)})


class TokenIssueView(_TokenView):
    action = "issue"

    def post(self, request, pk):
        server = self._server(request, pk)
        call = tokens.issue if self.action == "issue" else tokens.rotate
        issued = call(request.user, server, request=request._request)
        response = Response(
            {"token": issued.bearer, "key_id": issued.token.key_id, "results": self._tokens(request, server)},
            status=201,
        )
        response["Cache-Control"] = "no-store"
        return response


class TokenRotateView(TokenIssueView):
    action = "rotate"


class TokenRevokeView(_TokenView):
    def post(self, request, pk):
        server = self._server(request, pk)
        tokens.revoke(request.user, server, request=request._request)
        return Response({"results": self._tokens(request, server)})


# --- business numbers (O5) ------------------------------------------------------------------------------------------

BUSINESS = BUSINESS_READERS[0]
BUSINESS_CAP = 500


class _BusinessView(APIView):
    """``clients.business_metrics`` and nothing else (decision 21): a server or client permission alone gets 403, and
    holding one adds nothing here. Read only; the file is the ``activity`` export (decision 56)."""

    def get_permissions(self):
        return [IsAuthenticated(), _Holds(BUSINESS)]


class BusinessClientsView(_BusinessView):
    def get(self, request):
        clients = Client.business.for_user(request.user, BUSINESS)
        rows = list(clients.order_by("name", "id").values("id", "name", "status")[: BUSINESS_CAP + 1])
        latest = dict(
            BusinessDay.objects.for_user(request.user, BUSINESS)
            .filter(client_id__in=[row["id"] for row in rows[:BUSINESS_CAP]])
            .values("client_id")
            .annotate(last=Max("day"))
            .values_list("client_id", "last")
        )
        results = [
            {
                "id": str(row["id"]),
                "name": row["name"],
                "status": row["status"],
                "latest_day": latest[row["id"]].isoformat() if row["id"] in latest else None,
            }
            for row in rows[:BUSINESS_CAP]
        ]
        return Response({"results": results, "truncated": len(rows) > BUSINESS_CAP})


class CompanyBusinessView(_BusinessView):
    """The clients that count in the totals (``fleet.models.in_totals``) together and each one, over ``period`` (the
    last 30 days when none is named), each from the day it went live. A trial is not there; our own internal clients
    only with ``internal=true``: their numbers are tests."""

    def get(self, request):
        internal = request.query_params.get("internal", "false")
        if internal not in ("true", "false"):
            raise ValidationError({"internal": ["true or false."]})
        today = timezone.localdate()
        period = parse_period(request.query_params, today) or parse_period({"period": "30d"}, today)
        every = Client.business.for_user(request.user, BUSINESS)
        clients = in_totals(every)
        if internal == "true":
            clients |= every.filter(kind=Client.Kind.INTERNAL)
        rows = list(clients.order_by("name", "id").values("id", "name", "status"))
        days = BusinessDay.objects.for_user(request.user, BUSINESS).filter(client_id__in=[row["id"] for row in rows])
        days = counted_days(days)
        return Response(business.company(days, rows, today, period))


class ClientBusinessView(_BusinessView):
    def get(self, request, pk):
        client = Client.business.for_user(request.user, BUSINESS).filter(pk=pk).first()
        if client is None:
            raise NotFound
        days = BusinessDay.objects.for_user(request.user, BUSINESS).filter(client=client)
        today = timezone.localdate()
        data = business.overview(days, today, parse_period(request.query_params, today))
        data["client"] = {"id": str(client.pk), "name": client.name, "status": client.status}
        data["source_set"] = client.business_source_id is not None
        data["source_missing"] = business_source_missing(client)  # the "no business source" warning
        return Response(data)


# --- alert limits (O3) -----------------------------------------------------------------------------------------------

LIMIT_READERS = (*SERVER_READERS, limits.PERMISSION)


def _number(data: dict, name: str, *, integer: bool = False):
    if name not in data:
        raise Invalid(f"{name} is required (null for none).", "invalid")
    value = data[name]
    if value is None and not integer:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or (integer and not isinstance(value, int)):
        raise Invalid(f"{name} must be a number.", "invalid")
    return value


def _version(data: dict):
    value = data.get("version")
    return value if isinstance(value, int) and not isinstance(value, bool) else None


class FleetLimitsView(APIView):
    def get_permissions(self):
        return [IsAuthenticated(), _Holds(*LIMIT_READERS)]

    def get(self, request):
        held = rbac.effective_permissions(request.user)
        key = next(k for k in LIMIT_READERS if k in held)
        rows = list(AlertRule.objects.for_user(request.user, key).filter(server__isnull=True))
        return Response({"results": limits.describe(rows)})


class FleetLimitView(APIView):
    def get_permissions(self):
        return [IsAuthenticated(), _Holds(limits.PERMISSION)]

    def post(self, request, key):
        data = request.data if isinstance(request.data, dict) else {}
        limits.set_limit(
            request.user,
            key,
            server=None,
            warning=_number(data, "warning"),
            critical=_number(data, "critical"),
            sustained=_number(data, "sustained", integer=True),
            version=_version(data),
            request=request._request,
        )
        rows = list(AlertRule.objects.for_user(request.user, limits.PERMISSION).filter(server__isnull=True))
        return Response({"results": limits.describe(rows)})


class _ServerLimits(_TokenView):
    def get_permissions(self):
        if self.request.method in SAFE_METHODS:
            return [IsAuthenticated(), _Holds(*SERVER_READERS)]
        return [IsAuthenticated(), _Holds(*SERVER_READERS), _Holds(limits.PERMISSION)]

    def _answer(self, request, server) -> Response:
        key = _reader_key(request.user)
        rows = AlertRule.objects.for_user(request.user, key).filter(server__isnull=True) | AlertRule.objects.for_user(
            request.user, key
        ).filter(server=server)
        health = ServerHealth.objects.for_user(request.user, key).filter(server=server).first()
        return Response(
            {
                "results": limits.describe(list(rows), server.pk),
                "states": health.rules if health else {},
                "drift": health.drift if health else {},
            }
        )


class ServerLimitsView(_ServerLimits):
    def get(self, request, pk):
        return self._answer(request, self._server(request, pk))


class ServerLimitView(_ServerLimits):
    def post(self, request, pk, key):
        server = self._server(request, pk)
        data = request.data if isinstance(request.data, dict) else {}
        limits.set_limit(
            request.user,
            key,
            server=server,
            warning=_number(data, "warning"),
            critical=_number(data, "critical"),
            sustained=_number(data, "sustained", integer=True),
            version=_version(data),
            request=request._request,
        )
        return self._answer(request, server)


class ServerLimitClearView(_ServerLimits):
    def post(self, request, pk, key):
        server = self._server(request, pk)
        data = request.data if isinstance(request.data, dict) else {}
        limits.clear_override(request.user, key, server=server, version=_version(data), request=request._request)
        return self._answer(request, server)


# --- the status pages (O4) -------------------------------------------------------------------------------------------


def _costs(user) -> bool:
    return "servers.costs" in rbac.effective_permissions(user)


def _choice(params, name: str, choices, default: str | None = None) -> str | None:
    value = params.get(name) or default
    if value is not None and value not in choices:
        raise ValidationError({name: [f"One of {', '.join(choices)}."]})
    return value


class FleetStatusView(APIView):
    def get_permissions(self):
        return [IsAuthenticated(), _Holds(*SERVER_READERS)]

    def get(self, request):
        params = request.query_params
        key = _reader_key(request.user)
        client = params.get("client") or None
        if client is not None:
            try:
                client = str(uuid.UUID(client))
            except ValueError:
                raise ValidationError({"client": ["Not a valid id."]}) from None
        filters = {
            "state": _choice(params, "state", State.values),
            "client": client,
            "provider": params.get("provider", "").strip()[:100],
        }
        servers = Server.objects.for_user(request.user, key)
        return Response(status.fleet(request.user, key, servers, costs=_costs(request.user), filters=filters))


class _ServerStatus(_TokenView):
    def get_permissions(self):
        return [IsAuthenticated(), _Holds(*SERVER_READERS)]

    def _server(self, request, pk) -> Server:
        key = _reader_key(request.user)
        server = (
            Server.objects.for_user(request.user, key)
            .select_related("client", "installed_release")
            .filter(pk=pk)
            .first()
        )
        if server is None:
            raise NotFound
        return server


class ServerStatusView(_ServerStatus):
    def get(self, request, pk):
        server = self._server(request, pk)
        key = _reader_key(request.user)
        return Response(status.server_status(request.user, key, server, costs=_costs(request.user)))


class ServerHistoryView(_ServerStatus):
    def get(self, request, pk):
        params = request.query_params
        range_name = _choice(params, "range", tuple(status.RANGES), "24h")
        group = _choice(params, "group", tuple(status.GROUPS), "infrastructure")
        server = self._server(request, pk)
        return Response(status.history(request.user, _reader_key(request.user), server, range_name, group))


class ServerRoutesView(_ServerStatus):
    def get(self, request, pk):
        params = request.query_params
        window = _choice(params, "window", status.WINDOWS, "hour")
        sort = _choice(params, "sort", status.ROUTE_SORTS, "p95_ms")
        order = _choice(params, "order", ("asc", "desc"), "desc")
        page = params.get("page", "1")
        if not page.isdigit() or not 1 <= int(page) <= 1000:
            raise ValidationError({"page": ["A page number from 1."]})
        server = self._server(request, pk)
        return Response(
            status.routes(
                request.user, _reader_key(request.user), server, window=window, sort=sort, order=order, page=int(page)
            )
        )


@csrf_exempt  # no session, no cookie: the report token is the only credential (design/observability.md §5.1)
@require_POST
def report(request):
    answer = ingest.receive(request)
    if answer.status in (204, 401):
        return HttpResponse(status=answer.status)
    return JsonResponse({"code": answer.code}, status=answer.status)


# --- the provider's snapshot (decision 49): read only, and never a call to Contabo from a request --------------------


class _ProviderView(APIView):
    def get_permissions(self):
        return [IsAuthenticated(), _Holds(*SERVER_READERS), _Holds(provider.PERMISSION)]


class ProviderInstancesView(_ProviderView):
    def get(self, request):
        return Response(
            {
                "state": provider.state(request.user),
                "results": provider.instances(request.user, _reader_key(request.user)),
            }
        )


class ServerProviderView(_ProviderView):
    def get(self, request, pk):
        key = _reader_key(request.user)
        server = Server.objects.for_user(request.user, key).filter(pk=pk).first()
        if server is None:
            raise NotFound
        return Response(provider.server_view(request.user, key, server))


class ProviderRefreshView(_ProviderView):
    def post(self, request):
        if request.data:
            raise ValidationError({"non_field_errors": ["This request takes no fields."]})
        provider.request_refresh(request.user, request=request._request)
        return Response({"state": provider.state(request.user)}, status=202)
