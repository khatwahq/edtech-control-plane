"""``GET /api/clients/<id>/last-deploy/``: the client hub's last deploy, read only. The same permissions and scoping as
the deploy pages (a deploy reader and a client reader, ``views._deployments``). The newest run that reached the server
(``started_at`` set): a request that only dry-ran, was cancelled, expired or was refused before the run is not a deploy.
``version`` is the release asked for, ``running_version`` what the result line or the report said runs (validated
``vX.Y.Z``, else null); ``state`` and ``result`` are fixed codes. No output, reason or person."""

from __future__ import annotations

from rest_framework.exceptions import NotFound
from rest_framework.response import Response

from .views import _clients, _deployments, _View


class ClientLastDeployView(_View):
    http_method_names = ["get", "head", "options"]

    def get(self, request, pk):
        if not _clients(request.user).filter(pk=pk).exists():
            raise NotFound
        row = (
            _deployments(request.user)
            .filter(client_id=pk, started_at__isnull=False)
            .order_by("-started_at", "-created_at")
            .first()
        )
        if row is None:
            return Response({"last_deploy": None})
        return Response(
            {
                "last_deploy": {
                    "id": str(row.pk),
                    "server": {"id": str(row.server_id), "label": row.server.label},
                    "kind": row.kind,
                    "version": row.release.tag,
                    "running_version": row.running_version or None,
                    "state": row.state,
                    "result": row.result or None,
                    "started_at": row.started_at,
                    "finished_at": row.finished_at,
                }
            }
        )
