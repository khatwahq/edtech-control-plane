"""GAP 4, "prepare a new server" (docs/design/prepare-server.md): the API of the Servers sheet's Prepare dialog.
**Owners only**, every route (403 ``owner_required`` otherwise).

- ``GET /api/servers/<id>/prepare/``: the dialog's state: the provisioning key's public half, the usable releases, the
  latest prepare (its scrubbed log included) and ``blockers`` (the codes a request would be refused with now).
  ``POST``: request a prepare (``release``, ``confirm`` = the server's label; step-up ``deploy.provision``).
- ``POST .../prepare/keys/``: make the server's missing SSH keys in the ssh-worker (``new_provisioning_key``: replace a
  provisioning key that still works; step-up ``deploy.provision``). ``keys_request`` in the state says how it went.
- ``POST .../prepare/<prepare>/confirm-host-key/``: pin the presented fingerprint (``fingerprint``; step-up
  ``servers.set_host_key``).
- ``POST .../prepare/<prepare>/run/``: run the setup (``confirm``; step-up ``deploy.provision``).
- ``POST .../prepare/<prepare>/remove-key/``: remove the panel's root key again (``confirm``; ``deploy.provision``).
- ``POST .../prepare/<prepare>/cancel/``: cancel before the setup runs.

Never a private key, stdin or an unscrubbed line in an answer."""

from __future__ import annotations

from rest_framework import serializers, status
from rest_framework.exceptions import NotFound
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from fleet import services as fleet
from fleet.models import Server, ServerCredential
from rbac import services as rbac
from releases import services as releases

from . import provisioning, ssh_keys
from .exceptions import Forbidden
from .models import ServerPrepare, ServerPrepareStage
from .serializers import ClosedSerializer, EmptySerializer

HOST_COMMAND = "docker compose -f deploy/compose.prod.yml exec ssh-worker python manage.py ssh_key generate --server"


class _Owner(BasePermission):
    def has_permission(self, request, view):
        if not rbac.is_owner(request.user):
            raise Forbidden("Only an Owner may prepare a server.", "owner_required")
        return True


class RequestSerializer(ClosedSerializer):
    release = serializers.UUIDField()
    confirm = serializers.CharField(max_length=100)  # the server's label, typed


class LabelSerializer(ClosedSerializer):
    confirm = serializers.CharField(max_length=100)


class KeysSerializer(ClosedSerializer):
    new_provisioning_key = serializers.BooleanField(default=False)


class FingerprintSerializer(ClosedSerializer):
    fingerprint = serializers.CharField(max_length=50)


def _valid(serializer_class, request) -> dict:
    serializer = serializer_class(data=request.data)
    serializer.is_valid(raise_exception=True)
    return dict(serializer.validated_data)


BASELINE_FIELDS = (
    "status", "exit_code", "changed", "installed", "docker", "compose", "swap", "ssh_include", "timezone", "reason",
)  # fmt: skip


def _baseline_data(summary) -> dict | None:
    """The stored summary (written only by ``provisioning.parse_baseline``), its known keys only; None before it ran."""
    if not isinstance(summary, dict) or not summary:
        return None
    return {name: summary.get(name) for name in BASELINE_FIELDS}


def _stages_data(row: ServerPrepare) -> list[dict]:
    """The steps after the setup that have started, in their order; ``summary`` is None until the step answered."""
    rows = ServerPrepareStage.objects.filter(prepare=row)  # guard: unscoped-ok: the prepare the view shows an Owner
    return [
        {
            "name": stage.name,
            "started_at": stage.started_at,
            "finished_at": stage.finished_at,
            "exit_status": stage.exit_status,
            "lost": stage.lost,
            "summary": stage.summary or None,
            "log": stage.log,
        }
        for stage in rows
    ]


def _steps_after_setup(row: ServerPrepare) -> bool:
    """Whether this prepare goes on after the setup: a release that pins its server files does (from v1.3.1)."""
    try:
        return releases.listed_server_files(row.release) is not None
    except releases.ScriptsRefused:  # no longer usable: what ran says it
        return ServerPrepareStage.objects.filter(prepare=row).exists()  # guard: unscoped-ok: as in _stages_data


def _prepare_data(row: ServerPrepare | None, slug: str) -> dict | None:
    if row is None:
        return None
    return {
        "id": str(row.pk),
        "state": row.state,
        "failure_code": row.failure_code,
        "release": {"id": str(row.release_id), "tag": row.release.tag},
        "presented_fingerprint": row.presented_fingerprint,
        "confirmed_fingerprint": row.confirmed_fingerprint,
        "created_at": row.created_at,
        "confirmed_at": row.confirmed_at,
        "started_at": row.started_at,
        "finished_at": row.finished_at,
        "deadline": row.deadline,
        "exit_status": row.exit_status,
        "lost": row.lost,
        "result": {
            "status": row.result_status,
            "exit_code": row.result_exit_code,
            "changed": row.result_changed,
            "floor": row.result_floor,
            "release_key": row.result_release_pin,
            "reason": row.result_reason,
        },
        "log": row.log,
        # GAP 4b: the baseline's typed summary (empty until it ran), its session exit status and scrubbed log
        "baseline": _baseline_data(row.baseline),
        "baseline_exit_status": row.baseline_exit_status,
        "baseline_log": row.baseline_log,
        "stages": _stages_data(row),
        "steps_after_setup": _steps_after_setup(row),
        "root_line_removed": row.root_line_removed,
        "app_dir": f"/opt/edtech/{slug}" if slug else "",
        "version": row.version,
    }


class _Base(APIView):
    def get_permissions(self):
        return [IsAuthenticated(), _Owner()]

    def _server(self, pk) -> Server:
        # guard: unscoped-ok: an Owner (checked by the permission) reads any server
        server = Server.objects.select_related("client").filter(pk=pk).first()
        if server is None:
            raise NotFound
        return server

    def _prepare(self, server: Server, prepare_pk) -> ServerPrepare:
        # guard: unscoped-ok: a prepare of the server, for an Owner
        row = ServerPrepare.objects.select_related("release").filter(pk=prepare_pk, server=server).first()
        if row is None:
            raise NotFound
        return row

    def _answer(self, server_pk, code=status.HTTP_200_OK) -> Response:
        server = self._server(server_pk)
        client = server.client
        key = fleet.active_ssh_key(server.pk, ServerCredential.Kind.SSH_BOOTSTRAP)
        ops = fleet.active_ssh_key(server.pk, ServerCredential.Kind.SSH_EDTECH_OPS)
        # guard: unscoped-ok: the server's newest prepare, for an Owner
        latest = ServerPrepare.objects.select_related("release").filter(server=server).order_by("-created_at").first()
        slug = client.slug if client is not None else ""
        data = {
            "server": {
                "id": str(server.pk),
                "label": server.label,
                "status": server.status,
                "address": server.address,
                "ssh_host_key_fingerprint": server.ssh_host_key_fingerprint,
                "host_hold_until": server.host_hold_until if fleet.host_hold_active(server) else None,
                "client": None if client is None else {"id": str(client.pk), "name": client.name, "slug": client.slug},
                "archived": server.archived_at is not None,
            },
            "provisioning_key": None
            if key is None
            else {
                "public_key": key.public_key,
                "fingerprint": key.fingerprint,
                "expires_at": key.expires_at,
            },
            "edtech_ops_key": None if ops is None else {"fingerprint": ops.fingerprint},
            "keys_request": ssh_keys.latest(server),  # the newest "make the keys", or null
            "from_configured": bool(provisioning.configured_from()),
            "blockers": provisioning.blockers(server),  # what a request would be refused with now; [] = it may be made
            "releases": [{"id": str(release.pk), "tag": release.tag} for release in provisioning.usable_releases()],
            # verified releases not offered, with the fixed code (``baseline_missing``: built before the baseline)
            "refused_releases": [
                {"tag": release.tag, "code": code} for release, code in provisioning.refused_releases()
            ],
            "host_commands": {
                "provisioning_key": f"{HOST_COMMAND} {server.label} --kind bootstrap",
                "edtech_ops_key": f"{HOST_COMMAND} {server.label}",
            },
            "prepare": _prepare_data(latest, slug),
        }
        return Response(data, status=code)


class PrepareView(_Base):
    def get(self, request, pk):
        return self._answer(pk)

    def post(self, request, pk):
        data = _valid(RequestSerializer, request)
        server = self._server(pk)
        provisioning.request(
            request.user, server, release_id=data["release"], confirm_label=data["confirm"], request=request._request
        )
        return self._answer(pk, status.HTTP_202_ACCEPTED)


class KeysView(_Base):
    def post(self, request, pk):
        data = _valid(KeysSerializer, request)
        ssh_keys.request(
            request.user, self._server(pk), new_provisioning_key=data["new_provisioning_key"], request=request._request
        )
        return self._answer(pk, status.HTTP_202_ACCEPTED)


class ConfirmHostKeyView(_Base):
    def post(self, request, pk, prepare_pk):
        data = _valid(FingerprintSerializer, request)
        server = self._server(pk)
        provisioning.confirm_host_key(
            request.user, server, self._prepare(server, prepare_pk), fingerprint=data["fingerprint"],
            request=request._request,
        )  # fmt: skip
        return self._answer(pk)


class RunView(_Base):
    def post(self, request, pk, prepare_pk):
        data = _valid(LabelSerializer, request)
        server = self._server(pk)
        provisioning.run(
            request.user, server, self._prepare(server, prepare_pk), confirm_label=data["confirm"],
            request=request._request,
        )  # fmt: skip
        return self._answer(pk, status.HTTP_202_ACCEPTED)


class RemoveKeyView(_Base):
    def post(self, request, pk, prepare_pk):
        data = _valid(LabelSerializer, request)
        server = self._server(pk)
        provisioning.remove_key(
            request.user, server, self._prepare(server, prepare_pk), confirm_label=data["confirm"],
            request=request._request,
        )  # fmt: skip
        return self._answer(pk, status.HTTP_202_ACCEPTED)


class CancelView(_Base):
    def post(self, request, pk, prepare_pk):
        _valid(EmptySerializer, request)
        server = self._server(pk)
        provisioning.cancel(request.user, server, self._prepare(server, prepare_pk), request=request._request)
        return self._answer(pk)
