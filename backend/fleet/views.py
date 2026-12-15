"""fleet API (SECURITY_AND_PERMISSIONS.md §6.3). Default authentication and ``IsAuthenticated``, narrowed by catalog
permissions per method; every queryset comes from ``for_user(user, permission)``. There is no DELETE on a client or a
server: they are archived and restored.

| Route | GET | POST | PATCH |
| --- | --- | --- | --- |
| ``/api/clients/`` | clients.view or clients.manage | clients.manage (create) | |
| ``/api/clients/<id>/`` | clients.view or clients.manage | | clients.manage |
| ``/api/clients/<id>/archive/``, ``restore/`` | | clients.manage | |
| ``/api/clients/<id>/contacts/`` | | clients.manage (add) | |
| ``/api/clients/<id>/contacts/<cid>/`` | | | clients.manage |
| ``/api/clients/<id>/contacts/<cid>/remove/`` | | clients.manage | |
| ``/api/clients/<id>/pin/`` | | clients.manage (+ a release reader to set one) | |
| ``/api/clients/choices/`` | any client or server reader | | |
| ``/api/clients/<id>/business-source/`` | | servers.manage | |
| ``/api/clients/<id>/running/`` | a server or release reader: the release each server in service runs (read only) | | |
| ``/api/servers/`` | servers.view, servers.manage or servers.set_host_key | servers.manage (create) | |
| ``/api/servers/<id>/`` | servers.view, servers.manage or servers.set_host_key | | servers.manage |
| ``/api/servers/<id>/archive/``, ``restore/`` | | servers.manage | |
| ``/api/servers/<id>/host-key/`` | | servers.set_host_key (+ step-up) | |
| ``/api/servers/<id>/host-key/revert/`` | | an Owner (+ step-up), during the 1-hour hold | |
| ``/api/servers/<id>/installed/`` | | servers.manage (+ a release reader to set one) | |
| ``/api/servers/<id>/cost/`` | | servers.costs (and a server reader, to find it) | |
| ``/api/servers/<id>/maintenance/start/``, ``end/`` | | servers.manage | |

A server's cost fields appear in answers only for a reader who holds ``servers.costs``.

Every write but a create names the ``version`` it was made on (the client's for a contact): missing, 428
``version_required``; stale, 409 ``stale_version`` with the current ``version`` and state (``current``).
"""

from __future__ import annotations

from django.db.models import Prefetch, Q
from rest_framework import status
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import SAFE_METHODS, BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from rbac import services as rbac
from releases.models import RELEASE_READERS

from . import serializers as s
from . import services
from .exceptions import StaleVersion
from .models import (
    CLIENT_READERS,
    IN_SERVICE_SERVERS,
    SERVER_READERS,
    Client,
    ClientContact,
    MaintenanceWindow,
    Server,
    attention,
)


class Pages(PageNumberPagination):
    page_size = 50
    page_size_query_param = "page_size"
    max_page_size = 200


def _valid(serializer_class, request, *, partial: bool = False) -> dict:
    serializer = serializer_class(data=request.data, partial=partial)
    serializer.is_valid(raise_exception=True)
    return dict(serializer.validated_data)


def _reader_key(user, keys) -> str:
    held = rbac.effective_permissions(user)
    return next((key for key in keys if key in held), keys[0])


def _choice(params, name: str, choices) -> str | None:
    value = params.get(name)
    if value is None or value == "":
        return None
    if value not in choices:
        raise ValidationError({name: [f"One of {', '.join(choices)}."]})
    return value


def _flag(params, name: str) -> bool | None:
    value = params.get(name)
    if value in (None, ""):
        return None
    if value not in ("true", "false"):
        raise ValidationError({name: ["true or false."]})
    return value == "true"


class HoldsAny(BasePermission):
    """Narrows ``IsAuthenticated``: the user holds one of ``keys`` now, at any scope (the service decides again under
    the actor's row lock)."""

    def __init__(self, *keys: str):
        self.keys = keys

    def has_permission(self, request, view):
        held = rbac.effective_permissions(request.user)
        return any(key in held for key in self.keys)


class _MethodPermissions(APIView):
    read_permissions: tuple[str, ...] = ()
    write_permission = ""

    def get_permissions(self):
        if self.request.method in SAFE_METHODS or not self.write_permission:
            return [IsAuthenticated(), HoldsAny(*self.read_permissions)]
        return [IsAuthenticated(), HoldsAny(self.write_permission)]


def _stale_current(exc: StaleVersion, data: dict) -> None:
    exc.extra = {"version": data["version"], "current": data}


# --- clients ---------------------------------------------------------------------------------------------------------


class _ClientView(_MethodPermissions):
    read_permissions = CLIENT_READERS
    write_permission = "clients.manage"

    def _client(self, request, pk, key: str | None = None) -> Client:
        key = key or _reader_key(request.user, self.read_permissions)
        client = Client.objects.for_user(request.user, key).select_related("pinned_release").filter(pk=pk).first()
        if client is None:
            raise NotFound
        return client

    def _detail(self, request, pk, key: str | None = None) -> dict:
        key = key or _reader_key(request.user, self.read_permissions)
        client = self._client(request, pk, key)
        contacts = ClientContact.objects.for_user(request.user, key).filter(client=client)
        return s.ClientDetailSerializer(client, context={"contacts": contacts}).data

    def _write(self, request, pk, call):
        client = self._client(request, pk, "clients.manage")
        try:
            return call(client)
        except StaleVersion as exc:  # the actor passed every check: show them the client as it is now
            _stale_current(exc, self._detail(request, pk, "clients.manage"))
            raise


class ClientListView(_ClientView):
    def get(self, request):
        params = request.query_params
        clients = (
            Client.objects.for_user(request.user, _reader_key(request.user, self.read_permissions))
            .select_related("pinned_release")
            .annotate(in_service_servers=IN_SERVICE_SERVERS)  # the business-source warning flag, in the same query
            .order_by(*Client._meta.ordering)  # an aggregate drops the model's default ordering
        )
        wanted = _choice(params, "status", Client.Status.values)
        if wanted:
            clients = clients.filter(status=wanted)
        elif not _flag(params, "include_archived"):
            clients = clients.exclude(status=Client.Status.ARCHIVED)  # kept for history, hidden by default
        for name, choices in (
            ("stage", Client.Stage.values),
            ("kind", Client.Kind.values),
            ("support_policy", Client.SupportPolicy.values),
        ):
            if value := _choice(params, name, choices):
                clients = clients.filter(**{name: value})
        if search := params.get("search", "").strip()[:100]:
            clients = clients.filter(Q(name__icontains=search) | Q(slug__icontains=search))
        paginator = Pages()
        page = paginator.paginate_queryset(clients, request, view=self)
        return paginator.get_paginated_response(s.ClientSerializer(page, many=True).data)

    def post(self, request):
        client = services.create_client(
            request.user, data=_valid(s.ClientCreateSerializer, request), request=request._request
        )
        return Response(s.ClientSerializer(client).data, status=status.HTTP_201_CREATED)


class ClientDetailView(_ClientView):
    def get(self, request, pk):
        return Response(self._detail(request, pk))

    def patch(self, request, pk):
        data = _valid(s.ClientUpdateSerializer, request, partial=True)
        version = data.pop("version", None)
        self._write(
            request,
            pk,
            lambda client: services.update_client(
                request.user, client, changes=data, version=version, request=request._request
            ),
        )
        return Response(self._detail(request, pk, "clients.manage"))


class ClientArchiveView(_ClientView):
    archive = True

    def post(self, request, pk):
        version = _valid(s.VersionSerializer, request).get("version")
        action = services.archive_client if self.archive else services.restore_client
        self._write(request, pk, lambda client: action(request.user, client, version=version, request=request._request))
        return Response(self._detail(request, pk, "clients.manage"))


class ClientRestoreView(ClientArchiveView):
    archive = False


class ClientContactListView(_ClientView):
    def post(self, request, pk):
        data = _valid(s.ContactInputSerializer, request)
        version = data.pop("version", None)
        self._write(
            request,
            pk,
            lambda client: services.add_contact(
                request.user, client, data=data, version=version, request=request._request
            ),
        )
        return Response(self._detail(request, pk, "clients.manage"), status=status.HTTP_201_CREATED)


class ClientContactDetailView(_ClientView):
    def patch(self, request, pk, contact_pk):
        serializer = s.ContactInputSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        version = data.pop("version", None)
        self._write(
            request,
            pk,
            lambda client: services.update_contact(
                request.user, client, contact_pk, changes=data, version=version, request=request._request
            ),
        )
        return Response(self._detail(request, pk, "clients.manage"))


class ClientContactRemoveView(_ClientView):
    def post(self, request, pk, contact_pk):
        version = _valid(s.VersionSerializer, request).get("version")
        self._write(
            request,
            pk,
            lambda client: services.remove_contact(
                request.user, client, contact_pk, version=version, request=request._request
            ),
        )
        return Response(self._detail(request, pk, "clients.manage"))


class ClientPinView(_ClientView):
    def post(self, request, pk):
        data = _valid(s.ReleaseLinkSerializer, request)
        self._write(
            request,
            pk,
            lambda client: services.set_pin(
                request.user, client, release_id=data["release"], version=data.get("version"), request=request._request
            ),
        )
        return Response(self._detail(request, pk, "clients.manage"))


class ClientBusinessSourceView(APIView):
    """Changes which of the client's servers counts for its business numbers (design/observability.md §7.3), on the
    client's version. ``servers.manage`` finds the client through ``Client.choices`` (server writers see client
    names); the answer is the client's id, version and business source only."""

    def get_permissions(self):
        return [IsAuthenticated(), HoldsAny("servers.manage")]

    def _client(self, request, pk) -> Client:
        client = Client.choices.for_user(request.user, "servers.manage").filter(pk=pk).first()
        if client is None:
            raise NotFound
        return client

    @staticmethod
    def _state(client: Client) -> dict:
        source = str(client.business_source_id) if client.business_source_id else None
        return {"id": str(client.pk), "version": client.version, "business_source": source}

    def post(self, request, pk):
        data = _valid(s.BusinessSourceSerializer, request)
        client = self._client(request, pk)
        try:
            client = services.set_business_source(
                request.user, client, server_id=data["server"], version=data.get("version"), request=request._request
            )
        except StaleVersion as exc:
            _stale_current(exc, self._state(self._client(request, pk)))
            raise
        return Response(self._state(client))


CHOICES_CAP = 500


class ClientChoicesView(APIView):
    """Names for pickers and lists: id, name, kind, stage and status of up to ``CHOICES_CAP`` clients, archived ones
    only with ``include_archived=true``, filtered by ``search`` (the name). ``truncated`` says there were more: narrow
    the search. Open to client and server readers (the server pages show and pick clients by name)."""

    readers = (*CLIENT_READERS, *SERVER_READERS)

    def get_permissions(self):
        return [IsAuthenticated(), HoldsAny(*self.readers)]

    def get(self, request):
        clients = Client.choices.for_user(request.user, _reader_key(request.user, self.readers))
        if not _flag(request.query_params, "include_archived"):
            clients = clients.exclude(status=Client.Status.ARCHIVED)
        if search := request.query_params.get("search", "").strip()[:100]:
            clients = clients.filter(name__icontains=search)
        rows = list(clients.only("id", "name", "kind", "stage", "status")[: CHOICES_CAP + 1])
        return Response(
            {
                "results": s.ClientChoiceSerializer(rows[:CHOICES_CAP], many=True).data,
                "truncated": len(rows) > CHOICES_CAP,
            }
        )


class ClientRunningView(APIView):
    """What runs on a client's servers (the client finance page's Releases tab, PR F7b; design/finance.md §8): for each
    of its servers that is not archived or decommissioned, its label and the release recorded as running on it (id,
    tag, when it was recorded, ``attention``). Read only. Open to a server reader (through ``for_user``) and to a
    release reader: ``releases.view`` alone may see which release runs where (Supervisor, 15 Dec 21:25), and nothing
    else of a server (no address, plan, cost or notes) and nothing of the client (no name)."""

    readers = (*SERVER_READERS, *RELEASE_READERS)
    http_method_names = ["get", "head", "options"]

    def get_permissions(self):
        return [IsAuthenticated(), HoldsAny(*self.readers)]

    def get(self, request, pk):
        # guard: unscoped-ok: whether the client named exists; every reader here reads with scope all
        if not Client.objects.filter(pk=pk).exists():
            raise NotFound
        held = rbac.effective_permissions(request.user)
        server_key = next((key for key in SERVER_READERS if key in held), None)
        # guard: unscoped-ok: a release reader (scope all) reads only each server's label and its release
        unscoped = Server.objects.all()
        servers = Server.objects.for_user(request.user, server_key) if server_key is not None else unscoped
        rows = (
            servers.filter(client_id=pk, archived_at__isnull=True)
            .exclude(status=Server.Status.DECOMMISSIONED)
            .select_related("installed_release")
            .order_by("label")
        )
        return Response(
            {
                "results": [
                    {
                        "server": {"id": str(row.pk), "label": row.label},
                        "release": (
                            {"id": str(row.installed_release_id), "tag": row.installed_release.tag}
                            if row.installed_release_id
                            else None
                        ),
                        "recorded_at": row.installed_recorded_at,
                        "attention": attention(row.installed_release) if row.installed_release_id else None,
                    }
                    for row in rows[:200]
                ]
            }
        )


# --- servers ---------------------------------------------------------------------------------------------------------


def _servers(user, key: str):
    """Servers ``user`` may read under ``key``, with what the serializer reads (client, installed release, the open
    maintenance window)."""
    servers = Server.objects.for_user(user, key).select_related("client", "installed_release")
    return servers.prefetch_related(
        Prefetch(
            "maintenance_windows",
            queryset=MaintenanceWindow.objects.for_user(user, key).filter(ended_at__isnull=True),
            to_attr="open_windows",
        )
    )


def _server_context(user) -> dict:
    return {"costs": "servers.costs" in rbac.effective_permissions(user)}


class _ServerView(_MethodPermissions):
    read_permissions = SERVER_READERS
    write_permission = "servers.manage"

    def _server(self, request, pk, key: str | None = None) -> Server:
        key = key or _reader_key(request.user, self.read_permissions)
        server = _servers(request.user, key).filter(pk=pk).first()
        if server is None:
            raise NotFound
        return server

    def _data(self, request, pk, key: str | None = None) -> dict:
        return s.ServerSerializer(self._server(request, pk, key), context=_server_context(request.user)).data

    def _write(self, request, pk, call, key: str | None = "servers.manage"):
        server = self._server(request, pk, key)
        try:
            return call(server)
        except StaleVersion as exc:
            _stale_current(exc, self._data(request, pk, key))
            raise


class ServerListView(_ServerView):
    def get(self, request):
        params = request.query_params
        servers = _servers(request.user, _reader_key(request.user, self.read_permissions))
        archived = _flag(params, "archived")
        if archived is True:
            servers = servers.filter(archived_at__isnull=False)
        elif archived is False or not _flag(params, "include_archived"):
            servers = servers.filter(archived_at__isnull=True)
        if value := _choice(params, "status", Server.Status.values):
            servers = servers.filter(status=value)
        if provider := params.get("provider", "").strip()[:100]:
            servers = servers.filter(provider__iexact=provider)
        assigned = _flag(params, "assigned")
        if assigned is not None:
            servers = servers.filter(client__isnull=not assigned)
        if client := params.get("client"):
            try:
                servers = servers.filter(client_id=s.serializers.UUIDField().to_internal_value(client))
            except Exception:
                raise ValidationError({"client": ["Not a valid id."]}) from None
        if search := params.get("search", "").strip()[:100]:
            servers = servers.filter(label__icontains=search)
        paginator = Pages()
        page = paginator.paginate_queryset(servers, request, view=self)
        return paginator.get_paginated_response(
            s.ServerSerializer(page, many=True, context=_server_context(request.user)).data
        )

    def post(self, request):
        server = services.create_server(
            request.user, data=_valid(s.ServerCreateSerializer, request), request=request._request
        )
        return Response(self._data(request, server.pk, "servers.manage"), status=status.HTTP_201_CREATED)


class ServerDetailView(_ServerView):
    def get(self, request, pk):
        return Response(self._data(request, pk))

    def patch(self, request, pk):
        serializer = s.ServerUpdateSerializer(data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        version = data.pop("version", None)
        server = self._write(
            request,
            pk,
            lambda server: services.update_server(
                request.user, server, changes=data, version=version, request=request._request
            ),
        )
        return Response(self._data(request, server.pk, "servers.manage"))


class ServerArchiveView(_ServerView):
    archive = True

    def post(self, request, pk):
        version = _valid(s.VersionSerializer, request).get("version")
        action = services.archive_server if self.archive else services.restore_server
        server = self._write(
            request, pk, lambda server: action(request.user, server, version=version, request=request._request)
        )
        return Response(self._data(request, server.pk, "servers.manage"))


class ServerRestoreView(ServerArchiveView):
    archive = False


class ServerHostKeyView(_ServerView):
    write_permission = "servers.set_host_key"

    def post(self, request, pk):
        data = _valid(s.HostKeySerializer, request)
        version = data.pop("version", None)
        server = self._write(
            request,
            pk,
            lambda server: services.set_host_key(
                request.user, server, changes=data, version=version, request=request._request
            ),
            key="servers.set_host_key",
        )
        return Response(self._data(request, server.pk, "servers.set_host_key"))


class ServerHostKeyRevertView(_ServerView):
    """An Owner's instant revert of a held change of the address or host key (design/phase-3.md §2.1)."""

    write_permission = "servers.set_host_key"

    def post(self, request, pk):
        data = _valid(s.VersionSerializer, request)
        server = self._write(
            request,
            pk,
            lambda server: services.revert_host_key(
                request.user, server, version=data.get("version"), request=request._request
            ),
            key="servers.set_host_key",
        )
        return Response(self._data(request, server.pk, "servers.set_host_key"))


class ServerInstalledView(_ServerView):
    def post(self, request, pk):
        data = _valid(s.ReleaseLinkSerializer, request)
        server = self._write(
            request,
            pk,
            lambda server: services.set_installed(
                request.user, server, release_id=data["release"], version=data.get("version"), request=request._request
            ),
        )
        return Response(self._data(request, server.pk, "servers.manage"))


class ServerCostView(_ServerView):
    write_permission = "servers.costs"

    def post(self, request, pk):
        data = _valid(s.CostSerializer, request)
        version = data.pop("version", None)
        server = self._write(
            request,
            pk,
            lambda server: services.set_cost(
                request.user, server, changes=data, version=version, request=request._request
            ),
            key=None,  # found through the reader's own permission: servers.costs alone reads no server
        )
        return Response(self._data(request, server.pk))


class ServerMaintenanceStartView(_ServerView):
    def post(self, request, pk):
        data = _valid(s.MaintenanceStartSerializer, request)
        server = self._write(
            request,
            pk,
            lambda server: services.start_maintenance(
                request.user,
                server,
                reason=data["reason"],
                until=data["until"],
                version=data.get("version"),
                request=request._request,
            ),
        )
        return Response(self._data(request, server.pk, "servers.manage"))


class ServerMaintenanceEndView(_ServerView):
    def post(self, request, pk):
        version = _valid(s.VersionSerializer, request).get("version")
        server = self._write(
            request,
            pk,
            lambda server: services.end_maintenance(request.user, server, version=version, request=request._request),
        )
        return Response(self._data(request, server.pk, "servers.manage"))
