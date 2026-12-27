"""The "Server page" endpoints (``monitoring.server_page``), all GET and read only.

| Route | Who |
| --- | --- |
| ``/api/servers/<id>/page/`` | a server reader: identity and resources; ``cost`` only with ``servers.costs``, the |
| | provider's values only with ``servers.provider`` |
| ``/api/servers/<id>/page/backups/?kind=&page=`` | a server reader: the reported backup runs, 30 a page |
| ``/api/servers/<id>/page/metrics/?range=24h`` or ``7d`` | a server reader: 288 or 168 points a series |
| ``/api/servers/<id>/page/alerts/?page=`` | a server reader who may read alerts (``alerts.view`` or ``ack``) |
| ``/api/servers/<id>/page/activity/?filter=&page=`` | a server reader with ``audit.view`` (``own``: own events) |

``page/deploys/`` is ``deployments.server_page``.
"""

from __future__ import annotations

from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from fleet.models import SERVER_READERS, Server
from notifications.models import ALERT_READERS

from . import server_activity, server_page, status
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


def _page(request, last: int = 1000) -> int:
    page = request.query_params.get("page", "1")
    if not (page.isascii() and page.isdigit()) or not 1 <= int(page) <= last:
        raise ValidationError({"page": [f"A page number from 1 to {last}."]})
    return int(page)


class ServerPageView(_ServerPage):
    def get(self, request, pk):
        key, server = self._server(request, pk)
        return Response(server_page.overview(request.user, key, server, status.clock()))


class ServerPageBackupsView(_ServerPage):
    def get(self, request, pk):
        kind = request.query_params.get("kind") or None
        kinds = (*BackupRun.Kind.values, "dump")
        if kind is not None and kind not in kinds:
            raise ValidationError({"kind": [f"One of {', '.join(kinds)}."]})
        page = _page(request)
        key, server = self._server(request, pk)
        return Response(server_page.backups(request.user, key, server, kind=kind, page=page))


class ServerPageMetricsView(_ServerPage):
    def get(self, request, pk):
        name = request.query_params.get("range", "24h")
        if name not in server_page.METRIC_RANGES:
            raise ValidationError({"range": [f"One of {', '.join(server_page.METRIC_RANGES)}."]})
        key, server = self._server(request, pk)
        return Response(server_page.metrics(request.user, key, server, name, status.clock()))


class ServerPageAlertsView(_ServerPage):
    def get_permissions(self):
        return [*super().get_permissions(), _Holds(*ALERT_READERS)]

    def get(self, request, pk):
        page = _page(request)
        _, server = self._server(request, pk)
        return Response(server_page.alerts(request.user, server, page=page, now=status.clock()))


class ServerPageActivityView(_ServerPage):
    def get_permissions(self):
        return [*super().get_permissions(), _Holds(server_activity.PERMISSION)]

    def get(self, request, pk):
        chosen = request.query_params.get("filter", "all")
        if chosen not in server_activity.FILTERS:
            raise ValidationError({"filter": [f"One of {', '.join(server_activity.FILTERS)}."]})
        page = _page(request, server_activity.LAST_PAGE)
        key, server = self._server(request, pk)
        return Response(server_activity.activity(request.user, key, server, chosen=chosen, page=page))
