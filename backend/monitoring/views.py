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
| ``GET /api/business/clients/`` | ``clients.business_metrics``: the clients (id, name, status, last day with numbers) |
| ``GET /api/clients/<id>/business/`` | ``clients.business_metrics`` only: the client's business numbers (O5) |
| ``POST /hooks/report/`` | unauthenticated in the session sense: the report token (``ingest``) |

An answer that carries a new token is ``Cache-Control: no-store``; the token is in no log, audit event or alert.
"""

from __future__ import annotations

from django.db.models import Max
from django.http import HttpResponse, JsonResponse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from rest_framework.exceptions import NotFound
from rest_framework.permissions import SAFE_METHODS, BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from fleet.models import BUSINESS_READERS, SERVER_READERS, Client, Server
from rbac import services as rbac

from . import business, ingest, limits, tokens
from .exceptions import Invalid
from .models import AlertRule, BusinessDay, ReportToken, ServerHealth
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
    holding one adds nothing here. Read only; nothing is exported (decision 22)."""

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


class ClientBusinessView(_BusinessView):
    def get(self, request, pk):
        client = Client.business.for_user(request.user, BUSINESS).filter(pk=pk).first()
        if client is None:
            raise NotFound
        days = BusinessDay.objects.for_user(request.user, BUSINESS).filter(client=client)
        data = business.overview(days, timezone.localdate())
        data["client"] = {"id": str(client.pk), "name": client.name, "status": client.status}
        data["source_set"] = client.business_source_id is not None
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


@csrf_exempt  # no session, no cookie: the report token is the only credential (design/observability.md §5.1)
@require_POST
def report(request):
    answer = ingest.receive(request)
    if answer.status in (204, 401):
        return HttpResponse(status=answer.status)
    return JsonResponse({"code": answer.code}, status=answer.status)
