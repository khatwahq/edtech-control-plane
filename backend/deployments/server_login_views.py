"""Whose SSH key may log in to one server (``deployments.server_logins``). All of it: ``servers.access.manage``.

| Route | Method | |
| --- | --- | --- |
| ``/api/servers/<id>/access/`` | GET | the people, and what the server said last |
| ``/api/servers/<id>/access/refresh/`` | POST | reads the server again (202) |
| ``/api/servers/<id>/access/add/`` | POST ``{key_id}`` or ``{name, public_key}`` | 202; step-up ``servers.access`` |
| ``/api/servers/<id>/access/remove/`` | POST ``{fingerprint}`` | 202; step-up |
| ``/api/server-access/<id>/remove-everywhere/`` | POST | off the list and off every server; 202; step-up |
"""

from __future__ import annotations

from rest_framework import serializers
from rest_framework.exceptions import NotFound
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from fleet.models import Server

from . import server_logins
from .serializers import ClosedSerializer, EmptySerializer
from .views import _Holds


class AddSerializer(ClosedSerializer):
    key_id = serializers.UUIDField(required=False)
    name = serializers.CharField(max_length=80, required=False)
    public_key = serializers.CharField(max_length=20_000, required=False)  # the service says what is wrong with it

    def validate(self, data):
        if set(data) not in ({"key_id"}, {"name", "public_key"}):
            raise serializers.ValidationError("Send key_id, or name and public_key.")
        return data


class RemoveSerializer(ClosedSerializer):
    fingerprint = serializers.CharField(max_length=64)


class ServerLoginsView(APIView):
    http_method_names = ["get", "head", "options"]

    def get_permissions(self):
        return [IsAuthenticated(), _Holds(server_logins.PERMISSION)]

    def _server(self, pk) -> Server:
        # guard: unscoped-ok: servers.access.manage is granted with scope all only, and is checked above
        server = Server.objects.select_related("client").filter(pk=pk, archived_at__isnull=True).first()
        if server is None:
            raise NotFound
        return server

    def get(self, request, pk):
        return Response(server_logins.view(self._server(pk)))


class _Change(ServerLoginsView):
    http_method_names = ["post", "options"]
    body = EmptySerializer

    def post(self, request, pk):
        serializer = self.body(data=request.data)
        serializer.is_valid(raise_exception=True)
        server = self._server(pk)
        self.change(request, server, serializer.validated_data)
        return Response(server_logins.view(server), status=202)


class ServerLoginsRefreshView(_Change):
    def change(self, request, server, data):
        server_logins.refresh(request.user, server, request=request._request)


class ServerLoginsAddView(_Change):
    body = AddSerializer

    def change(self, request, server, data):
        server_logins.add(
            request.user, server, entry_id=data.get("key_id"), name=data.get("name", ""),
            public_key=data.get("public_key", ""), request=request._request,
        )  # fmt: skip


class ServerLoginsRemoveView(_Change):
    body = RemoveSerializer

    def change(self, request, server, data):
        server_logins.remove(request.user, server, fingerprint=data["fingerprint"], request=request._request)


class RemoveEverywhereView(APIView):
    http_method_names = ["post", "options"]

    def get_permissions(self):
        return [IsAuthenticated(), _Holds(server_logins.PERMISSION)]

    def post(self, request, pk):
        EmptySerializer(data=request.data).is_valid(raise_exception=True)
        entry = server_logins.remove_everywhere(request.user, pk, request=request._request)
        return Response({"id": str(entry.pk), "servers": server_logins.still_on(entry)}, status=202)
