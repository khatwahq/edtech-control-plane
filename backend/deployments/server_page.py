"""The Server page's deploys table: ``GET /api/servers/<id>/page/deploys/?page=``.

Who may read it: a server reader who could read these deployments on the deploy pages (a deploy reader and a client
reader, rows of the clients they may see). A deployment is listed once its run started on the server; the row's ``id``
opens ``/api/deployments/<id>/`` with its parsed steps. Codes only: no reason, output or raw line.
"""

from __future__ import annotations

from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from fleet.models import CLIENT_READERS, SERVER_READERS, Client, Server
from rbac import services as rbac

from .models import DEPLOY_READERS, Deployment

PAGE = 20
S = Deployment.State
OUTCOMES = {
    S.VERIFIED: "done",
    S.VERIFIED_ROLLED_BACK: "rolled_back",
    S.FAILED_NOTHING_CHANGED: "failed",
    S.BLOCKED_BY_MIGRATION_GATE: "failed",
    S.FAILED_AFTER_MIGRATE: "failed",
    S.RUNNING: "running",
    S.VERIFYING: "running",
    S.RECONCILED: "reconciled",
}  # every other state of a started run (unknown, needs_human, degraded) needs a person: "attention"


class _Holds(BasePermission):
    def __init__(self, *keys: str):
        self.keys = keys

    def has_permission(self, request, view):
        held = rbac.effective_permissions(request.user)
        return any(key in held for key in self.keys)


def _key(user, keys) -> str:
    held = rbac.effective_permissions(user)
    return next((key for key in keys if key in held), keys[0])


def _row(row: Deployment) -> dict:
    took = row.finished_at - row.started_at if row.finished_at else None
    return {
        "id": str(row.pk),
        "tag": row.release.tag,
        "kind": row.kind,
        "state": row.state,
        "result": row.result or None,
        "outcome": OUTCOMES.get(row.state, "attention"),
        "requested_by": row.job.requested_by.email,
        "started_at": row.started_at.isoformat(),
        "finished_at": row.finished_at.isoformat() if row.finished_at else None,
        "duration_s": int(took.total_seconds()) if took is not None else None,
    }


class ServerDeploysView(APIView):
    def get_permissions(self):
        return [IsAuthenticated(), _Holds(*SERVER_READERS), _Holds(*DEPLOY_READERS), _Holds(*CLIENT_READERS)]

    def get(self, request, pk):
        page = request.query_params.get("page", "1")
        if not (page.isascii() and page.isdigit()) or not 1 <= int(page) <= 1000:
            raise ValidationError({"page": ["A page number from 1 to 1000."]})
        user = request.user
        server = Server.objects.for_user(user, _key(user, SERVER_READERS)).filter(pk=pk).first()
        if server is None:
            raise NotFound
        clients = Client.objects.for_user(user, _key(user, CLIENT_READERS)).values("pk")
        rows = Deployment.objects.for_user(user, _key(user, DEPLOY_READERS)).filter(
            server=server, client__in=clients, started_at__isnull=False
        )
        total = rows.count()
        pages = max(1, -(-total // PAGE))
        number = min(int(page), pages)
        found = rows.select_related("release", "job__requested_by").order_by("-started_at", "id")
        return Response(
            {
                "results": [_row(row) for row in found[(number - 1) * PAGE : number * PAGE]],
                "page": number,
                "pages": pages,
                "count": total,
                "page_size": PAGE,
            }
        )
