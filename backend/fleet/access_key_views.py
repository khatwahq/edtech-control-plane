"""The "Server access" list's API (O4; ``fleet.access_keys``). Every change is a POST (CSRF) with a step-up.

| Route | Method | Permission |
| --- | --- | --- |
| ``/api/server-access/`` | GET: the listed keys, and removed ones still on a server | servers.access.manage |
| ``/api/server-access/`` | POST ``{name, public_key}``: add | servers.access.manage (+ step-up) |
| ``/api/server-access/<id>/remove/`` | POST: take it off the list | servers.access.manage (+ step-up) |
"""

from __future__ import annotations

from collections import defaultdict

from rest_framework import serializers, status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from . import access_keys
from .models import AccessKey, AccessKeyPlacement, Server
from .views import HoldsAny


class AddSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=80)
    public_key = serializers.CharField(max_length=20_000)  # the service answers a long or private key in its own words


def _rows(user, keys) -> list[dict]:
    keys = list(keys.select_related("added_by", "removed_by"))
    servers = defaultdict(list)
    placements = AccessKeyPlacement.objects.for_user(user, access_keys.PERMISSION).filter(
        entry__fingerprint__in=[key.fingerprint for key in keys]  # by the key: somebody listed again has it still
    )
    for placement in placements.select_related("server", "entry").order_by("server__label", "server_id"):
        server, found = placement.server, servers[placement.entry.fingerprint]
        gone = server.archived_at is not None or server.status == Server.Status.DECOMMISSIONED
        one = {"id": str(server.pk), "label": server.label, "archived": gone}  # the key may open it all the same
        if one not in found:
            found.append(one)
    return [
        {
            "id": str(key.pk),
            "name": key.name,
            "type": key.public_line.split()[0],
            "fingerprint": key.fingerprint,
            "added_by": key.added_by.name or key.added_by.email,
            "added_at": key.created_at,
            "removed_by": (key.removed_by.name or key.removed_by.email) if key.removed_by else None,
            "removed_at": key.removed_at,
            "servers": servers[key.fingerprint],
        }
        for key in keys
    ]


class ServerAccessView(APIView):
    def get_permissions(self):
        return [IsAuthenticated(), HoldsAny(access_keys.PERMISSION)]

    def get(self, request):
        rows = _rows(request.user, AccessKey.objects.for_user(request.user, access_keys.PERMISSION))
        listed = {row["fingerprint"] for row in rows if row["removed_at"] is None}
        gone = [row for row in rows if row["fingerprint"] not in listed and row["servers"]]
        return Response(
            {
                "keys": [row for row in rows if row["removed_at"] is None],
                "removed": gone,
            }
        )

    def post(self, request):
        serializer = AddSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        key = access_keys.add(request.user, **serializer.validated_data, request=request._request)
        return Response(_one(request.user, key), status=status.HTTP_201_CREATED)


class ServerAccessRemoveView(APIView):
    def get_permissions(self):
        return [IsAuthenticated(), HoldsAny(access_keys.PERMISSION)]

    def post(self, request, pk):
        return Response(_one(request.user, access_keys.remove(request.user, pk, request=request._request)))


def _one(user, key: AccessKey) -> dict:
    return _rows(user, AccessKey.objects.for_user(user, access_keys.PERMISSION).filter(pk=key.pk))[0]
