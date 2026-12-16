"""GAP 15, panel endpoints (deployments.endpoints): the API of the Server sheet's "Panel endpoints" section. **Owners
only**, every route (403 ``owner_required`` otherwise).

- ``GET /api/servers/<id>/endpoints/``: the panel's own values, what the server holds (its newest parsed result line),
  the mismatch and the newest job.
- ``POST .../endpoints/show/``: look again (``panel-endpoints show``; nothing changes on the server).
- ``POST .../endpoints/set/``: ``scope`` (``server``, ``client`` or ``all``) and ``confirm`` (the server's label, the
  client's slug or ``all servers``); step-up ``servers.endpoints``. No value is taken from the request: the panel's own
  are sent. The answer lists the jobs made and the servers skipped, with why.

Never stdin, a key or the server's raw output in an answer."""

from __future__ import annotations

from rest_framework import serializers, status
from rest_framework.exceptions import NotFound
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from fleet.models import Server
from rbac import services as rbac

from . import endpoints
from .exceptions import Forbidden
from .serializers import ClosedSerializer, EmptySerializer


class _Owner(BasePermission):
    def has_permission(self, request, view):
        if not rbac.is_owner(request.user):
            raise Forbidden("Only an Owner may see or change a server's panel endpoints.", "owner_required")
        return True


class SetSerializer(ClosedSerializer):
    scope = serializers.ChoiceField(choices=endpoints.SCOPES)
    confirm = serializers.CharField(max_length=100)


class _Base(APIView):
    def get_permissions(self):
        return [IsAuthenticated(), _Owner()]

    def _server(self, pk) -> Server:
        # guard: unscoped-ok: an Owner (checked by the permission) reads any server
        server = Server.objects.select_related("client").filter(pk=pk).first()
        if server is None:
            raise NotFound
        return server

    def _answer(self, pk, code=status.HTTP_200_OK, **extra) -> Response:
        return Response({**endpoints.view(self._server(pk)), **extra}, status=code)


class EndpointsView(_Base):
    def get(self, request, pk):
        return self._answer(pk)


class ShowView(_Base):
    def post(self, request, pk):
        EmptySerializer(data=request.data).is_valid(raise_exception=True)
        endpoints.request_show(request.user, self._server(pk), request=request._request)
        return self._answer(pk, status.HTTP_202_ACCEPTED)


class SetView(_Base):
    def post(self, request, pk):
        serializer = SetSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        created, skipped = endpoints.request_update(
            request.user, self._server(pk), scope=data["scope"], confirm=data["confirm"], request=request._request
        )
        return self._answer(
            pk,
            status.HTTP_202_ACCEPTED,
            queued=[{"server": {"id": str(row.server_id), "label": row.server.label}, "job": str(row.pk)}
                    for row in created],
            skipped=[{"server": {"id": str(item.server_id), "label": item.label}, "code": item.code,
                      "message": item.message} for item in skipped],
        )  # fmt: skip
