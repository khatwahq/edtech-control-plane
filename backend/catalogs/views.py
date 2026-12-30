"""Settings, Catalogs (``/api/catalogs/``; SECURITY_AND_PERMISSIONS.md §6.2zk). There is no DELETE.

| Route | GET | POST | PATCH |
| --- | --- | --- | --- |
| ``/api/catalogs/`` (the five lists, hidden entries included) | a server reader | | |
| ``/api/catalogs/<list>/`` (``<list>``: a name in ``services.KINDS``) | | servers.manage (add) | |
| ``/api/catalogs/currencies/`` (also read alone, without use counts) | any signed-in staff | servers.manage | |
| ``/api/catalogs/<list>/<id>/`` | | | servers.manage |
| ``/api/catalogs/<list>/order/`` (one list's full new order) | | servers.manage | |

A plan's price needs ``servers.costs`` too, to read or to write.
"""

from __future__ import annotations

from rest_framework import status
from rest_framework.exceptions import NotFound
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from fleet.models import SERVER_READERS
from rbac import services as rbac

from . import serializers as s
from . import services
from .exceptions import StaleVersion


class _ReadsServers(BasePermission):
    def has_permission(self, request, view):
        held = rbac.effective_permissions(request.user)
        return any(key in held for key in SERVER_READERS)


def _data(user, *kinds) -> dict:
    uses, prices = services.UseCount(user), services.sees_prices(user)
    return {
        kind.name: [s.entry_data(kind, row, uses, prices=prices) for row in services.entries(user, kind)]
        for kind in kinds
    }


class CatalogsView(APIView):
    permission_classes = [IsAuthenticated, _ReadsServers]

    def get(self, request):
        return Response(_data(request.user, *services.KINDS.values()))


class _WriteView(APIView):
    """Writes only: ``services.may_write`` comes first, so a refused caller never gets a 400 or a 404."""

    permission_classes = [IsAuthenticated]
    list_name = ""

    @property
    def kind(self):
        return services.KINDS[self.list_name]

    def _input(self, serializer_class, request, *, partial=False) -> dict:
        serializer = serializer_class(data=request.data, partial=partial)
        serializer.is_valid(raise_exception=True)
        return dict(serializer.validated_data)

    def _entry(self, request, pk) -> dict:
        row = services.entries(request.user, self.kind).get(pk=pk)
        return s.entry_data(self.kind, row, services.UseCount(request.user), prices=services.sees_prices(request.user))


class EntryCreateView(_WriteView):
    def post(self, request):
        services.may_write(request.user, request=request._request)
        values = self._input(s.INPUTS[self.list_name][0], request)
        row = services.create(request.user, self.kind, values=values, request=request._request)
        return Response(self._entry(request, row.pk), status=status.HTTP_201_CREATED)


class CurrenciesView(EntryCreateView):
    """The currencies alone, for every form that offers one: whoever records money may hold no server permission."""

    def get(self, request):
        return Response({"results": [s.entry_data(self.kind, row) for row in services.currencies()]})


class EntryDetailView(_WriteView):
    def patch(self, request, pk):
        services.may_write(request.user, request=request._request)
        changes = self._input(s.INPUTS[self.list_name][1], request, partial=True)
        version = changes.pop("version", None)
        row = services.entries(request.user, self.kind).filter(pk=pk).first()
        if row is None:
            raise NotFound
        try:
            services.update(request.user, self.kind, row, changes=changes, version=version, request=request._request)
        except StaleVersion as exc:  # the actor passed every check: show them the entry as it is now
            current = self._entry(request, pk)
            exc.extra = {"version": current["version"], "current": current}
            raise
        return Response(self._entry(request, pk))


class EntryOrderView(_WriteView):
    def post(self, request):
        services.may_write(request.user, request=request._request)
        items = self._input(s.Order, request)["items"]
        try:
            services.reorder(
                request.user,
                self.kind,
                items=[(item["id"], item.get("version")) for item in items],
                request=request._request,
            )
        except StaleVersion as exc:  # the lists as they are now, to reload
            exc.extra = {"current": _data(request.user, self.kind)[self.list_name]}
            raise
        return Response({"results": _data(request.user, self.kind)[self.list_name]})
