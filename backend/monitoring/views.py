"""monitoring's endpoints.

| Route | Who |
| --- | --- |
| ``GET /api/servers/<id>/report-tokens/`` | a server reader: key ids and dates of the server's tokens |
| ``POST /api/servers/<id>/report-tokens/issue/`` | ``servers.secrets``, an Owner, a fresh step-up: the token, once |
| ``POST /api/servers/<id>/report-tokens/rotate/`` | the same: the replacement token, once |
| ``POST /api/servers/<id>/report-tokens/revoke/`` | ``servers.secrets`` and a fresh step-up |
| ``POST /hooks/report/`` | unauthenticated in the session sense: the report token (``ingest``) |

An answer that carries a new token is ``Cache-Control: no-store``; the token is in no log, audit event or alert.
"""

from __future__ import annotations

from django.http import HttpResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from rest_framework.exceptions import NotFound
from rest_framework.permissions import SAFE_METHODS, BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from fleet.models import SERVER_READERS, Server
from rbac import services as rbac

from . import ingest, tokens
from .models import ReportToken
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


@csrf_exempt  # no session, no cookie: the report token is the only credential (design/observability.md §5.1)
@require_POST
def report(request):
    answer = ingest.receive(request)
    if answer.status in (204, 401):
        return HttpResponse(status=answer.status)
    return JsonResponse({"code": answer.code}, status=answer.status)
