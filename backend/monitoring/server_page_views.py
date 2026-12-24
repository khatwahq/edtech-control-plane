"""The "Server page" endpoints (``monitoring.server_page``), all GET and read only.

| Route | Who |
| --- | --- |
| ``/api/servers/<id>/page/`` | a server reader: identity and resources; ``cost`` only with ``servers.costs``, the |
| | provider's values only with ``servers.provider`` |
| ``/api/servers/<id>/page/backups/?kind=&page=`` | a server reader: the reported backup runs, 30 a page |
| ``/api/servers/<id>/page/metrics/?range=24h`` or ``7d`` | a server reader: 288 or 168 points a series |
"""

from __future__ import annotations

from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from fleet.models import SERVER_READERS, Server

from . import server_page, status
from .models import BackupRun
from .views import _Holds, _reader_key


class _ServerPage(APIView):
    def get_permissions(self):
        return [IsAuthenticated(), _Holds(*SERVER_READERS)]

    def _server(self, request, pk) -> tuple[str, Server]:
        key = _reader_key(request.user)
        servers = Server.objects.for_user(request.user, key).select_related("client", "installed_release")
        server = servers.filter(pk=pk).first()
        if server is None:
            raise NotFound
        return key, server


class ServerPageView(_ServerPage):
    def get(self, request, pk):
        key, server = self._server(request, pk)
        return Response(server_page.overview(request.user, key, server, status.clock()))


class ServerPageBackupsView(_ServerPage):
    def get(self, request, pk):
        kind = request.query_params.get("kind") or None
        if kind is not None and kind not in BackupRun.Kind.values:
            raise ValidationError({"kind": [f"One of {', '.join(BackupRun.Kind.values)}."]})
        page = request.query_params.get("page", "1")
        if not (page.isascii() and page.isdigit()) or not 1 <= int(page) <= 1000:
            raise ValidationError({"page": ["A page number from 1."]})
        key, server = self._server(request, pk)
        return Response(server_page.backups(request.user, key, server, kind=kind, page=int(page)))


class ServerPageMetricsView(_ServerPage):
    def get(self, request, pk):
        name = request.query_params.get("range", "24h")
        if name not in server_page.METRIC_RANGES:
            raise ValidationError({"range": [f"One of {', '.join(server_page.METRIC_RANGES)}."]})
        key, server = self._server(request, pk)
        return Response(server_page.metrics(request.user, key, server, name, status.clock()))
