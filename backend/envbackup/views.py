"""The sealed env backup vault's API (R27, decision 51). Every change is a POST (CSRF); there is no update or delete.

| Route | Method | Permission |
| --- | --- | --- |
| ``/api/env-backups/`` | GET: every client and the state of its copies | env_backups.view |
| ``/api/clients/<id>/env-backups/`` | GET: states, versions, drills | env_backups.view |
| ``/api/clients/<id>/env-backups/`` | POST: upload | env_backups.upload (+ step-up) |
| ``/api/env-backups/<id>/download/`` | POST: the armored file | env_backups.download (+ step-up) |
| ``/api/env-backups/<id>/drills/`` | POST: a drill result | env_backups.drill |
"""

from __future__ import annotations

from django.http import HttpResponse
from rest_framework import serializers, status
from rest_framework.exceptions import NotFound
from rest_framework.parsers import JSONParser
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from fleet.models import Client
from rbac import services as rbac

from . import services
from .models import RestoreDrill, SealedCopy


def require(key: str) -> type[BasePermission]:
    """Narrows ``IsAuthenticated``: the user holds ``key`` now (a write is checked again under the account lock)."""

    class Holds(BasePermission):
        def has_permission(self, request, view):
            return key in rbac.effective_permissions(request.user)

    Holds.__name__ = Holds.__qualname__ = f"Holds[{key}]"
    return Holds


class UploadSerializer(serializers.Serializer):
    # no max_length: the service refuses a large file with its own code, before anything is parsed
    blob = serializers.CharField(trim_whitespace=False)
    server = serializers.UUIDField(required=False, allow_null=True)


class DrillSerializer(serializers.Serializer):
    result = serializers.ChoiceField(choices=RestoreDrill.Result.choices)
    performed_on = serializers.DateField(required=False, allow_null=True)


def _valid(serializer_class, request) -> dict:
    serializer = serializer_class(data=request.data)
    serializer.is_valid(raise_exception=True)
    return dict(serializer.validated_data)


def _copy(copy: SealedCopy) -> dict:
    return {
        "id": str(copy.pk),
        "server": str(copy.server_id) if copy.server_id else None,
        "number": copy.number,
        "sha256": copy.sha256,
        "size": copy.size,
        "uploaded_at": copy.created_at,
        "uploaded_by": str(copy.uploaded_by_id) if copy.uploaded_by_id else None,  # None: fetched by the panel
    }


def _drill(drill: RestoreDrill) -> dict:
    return {
        "id": str(drill.pk),
        "copy": str(drill.copy_id),
        "copy_number": drill.copy.number,
        "result": drill.result,
        "performed_on": drill.performed_on,
        "recorded_by": str(drill.recorded_by_id),
    }


def _state(server_id, state: dict) -> dict:
    return {
        "server": str(server_id) if server_id else None,
        "latest": _copy(state["latest"]),
        "last_drill": _drill(state["last"]) if state["last"] else None,
        "drill_due_on": state["drill_due_on"],
        "drill_overdue": state["drill_overdue"],
        "recipient_current": state["recipient_current"],
    }


class OverviewView(APIView):
    permission_classes = [IsAuthenticated, require("env_backups.view")]

    def get(self, request):
        states = services.scope_states(
            SealedCopy.objects.for_user(request.user, "env_backups.view"),
            RestoreDrill.objects.for_user(request.user, "env_backups.view"),
        )
        # guard: unscoped-ok: env_backups.view (scope all) shows every client's name and whether it has a copy
        clients = Client.objects.exclude(status=Client.Status.ARCHIVED).values("id", "name", "slug")
        return Response(
            {
                "configured": bool(services.configured_tag()),
                "clients": [
                    {
                        "id": str(client["id"]),
                        "name": client["name"],
                        "slug": client["slug"],
                        "scopes": [_state(key[1], state) for key, state in states.items() if key[0] == client["id"]],
                    }
                    for client in clients.order_by("name", "id")
                ],
            }
        )


class ClientCopiesView(APIView):
    parser_classes = [JSONParser]

    def get_permissions(self):
        key = "env_backups.upload" if self.request.method == "POST" else "env_backups.view"
        return [IsAuthenticated(), require(key)()]

    def get(self, request, pk):
        # guard: unscoped-ok: env_backups.view (scope all): only whether the client exists
        if not Client.objects.filter(pk=pk).exists():
            raise NotFound
        copies = SealedCopy.objects.for_user(request.user, "env_backups.view").filter(client_id=pk)
        drills = RestoreDrill.objects.for_user(request.user, "env_backups.view").filter(copy__client_id=pk)
        states = services.scope_states(copies, drills)
        return Response(
            {
                "configured": bool(services.configured_tag()),
                "scopes": [_state(key[1], state) for key, state in states.items()],
                "copies": [_copy(c) for c in copies.defer("armored")],
                "drills": [_drill(d) for d in drills.select_related("copy").defer("copy__armored")],
            }
        )

    def post(self, request, pk):
        data = _valid(UploadSerializer, request)
        copy = services.upload(
            request.user, pk, blob=data["blob"], server_id=data.get("server"), request=request._request
        )
        return Response(_copy(copy), status=status.HTTP_201_CREATED)


class DownloadView(APIView):
    permission_classes = [IsAuthenticated, require("env_backups.download")]

    def post(self, request, pk):
        copy, armored = services.download(request.user, pk, request=request._request)
        response = HttpResponse(armored, content_type="text/plain; charset=us-ascii")
        response["Content-Disposition"] = f'attachment; filename="{copy.client.slug}-env-v{copy.number}.age.txt"'
        response["Cache-Control"] = "no-store"
        response["X-Content-SHA256"] = copy.sha256
        return response


class DrillView(APIView):
    permission_classes = [IsAuthenticated, require("env_backups.drill")]
    parser_classes = [JSONParser]

    def post(self, request, pk):
        data = _valid(DrillSerializer, request)
        drill = services.record_drill(
            request.user,
            pk,
            result=data["result"],
            performed_on=data.get("performed_on"),
            request=request._request,
        )
        return Response(_drill(drill), status=status.HTTP_201_CREATED)
