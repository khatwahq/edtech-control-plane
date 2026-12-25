"""features API (design/phase-3.md §3.3, §3.4). **Record only**: no route signs, writes, sends or offers a features
file. Every route needs ``features.manage`` (decision 27: any role may hold it; no read-only access is given to other
roles, PR 3d's open decision); the client routes also need a client reader. Every write needs a fresh step-up
(purpose ``features.manage``) and names the version it was made on.

| Route | GET | POST | PATCH |
| --- | --- | --- | --- |
| ``/api/features/catalog/`` | the catalog the panel knows, its groups, and the platform commit it was copied from | | |
| ``/api/features/packages/`` | packages (``?archived=true|false|all``, default not archived) | create | |
| ``/api/features/packages/<id>/`` | a package, and the clients on an older version of it | | edit |
| ``/api/features/packages/<id>/archive/``, ``restore/`` | | archive, restore | |
| ``/api/clients/<id>/package/`` | the package the client is meant to have; is it the confirmed set | choose | |
| ``/api/clients/<id>/package/reapply/`` | | move it to the package's current version | |
| ``/api/clients/<id>/features/powered-by/`` | the "Powered by Khatwa" switch | set it (``features.sign``) | |
| ``/api/clients/<id>/suspend/``, ``unsuspend/`` | | suspend or un-suspend (``clients.suspend``, step-up; PR 3i) | |
| ``/api/clients/<id>/suspend/approve/`` | | a second Owner approves the held suspend now (step-up; 17 Dec) | |

The suspension's state ("suspension pending" and the rest) is read from ``/api/clients/<id>/suspension/``
(``deployments``: it needs what each server reports).
"""

from __future__ import annotations

from rest_framework import status
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from fleet.models import CLIENT_READERS, Client
from rbac import services as rbac

from . import catalog, services, signing, suspension
from .exceptions import StaleVersion
from .models import (
    PERMISSION,
    READERS,
    SIGN,
    ChosenPackage,
    FeatureFile,
    MacRotation,
    Package,
    SignEvent,
    SigningRequest,
)
from .serializers import (
    ApproveSerializer,
    CancelSerializer,
    ChooseSerializer,
    FeatureFileSerializer,
    MacRotationCheckSerializer,
    MacRotationRequestSerializer,
    MacRotationSerializer,
    PackageCreateSerializer,
    PackageEditSerializer,
    PackageSerializer,
    PoweredBySerializer,
    ReapplySerializer,
    SigningRequestSerializer,
    SignSerializer,
    SuspendSerializer,
    VersionSerializer,
)

# ``delivery`` of a chosen package: what the client's newest confirmed features file says of the chosen set
NOTHING, OTHER, CURRENT = "nothing", "other_set", "current"
DELIVERY_NOTES = {
    NOTHING: "Chosen package: what this client is meant to have. No features file is confirmed by its server yet.",
    OTHER: "Chosen package: what this client is meant to have. Its server confirmed another set, and runs "
    "that one until a features file with this set is signed and confirmed.",
    CURRENT: "The client's server confirmed exactly this set.",
}


class _Holds(BasePermission):
    def __init__(self, *keys: str):
        self.keys = keys

    def has_permission(self, request, view):
        held = rbac.effective_permissions(request.user)
        return any(key in held for key in self.keys)


def _valid(serializer_class, request) -> dict:
    serializer = serializer_class(data=request.data)
    serializer.is_valid(raise_exception=True)
    return dict(serializer.validated_data)


def _client_reader(user) -> str | None:
    held = rbac.effective_permissions(user)
    return next((key for key in CLIENT_READERS if key in held), None)


class _FeaturesView(APIView):
    def get_permissions(self):
        return [IsAuthenticated(), _Holds(PERMISSION)]


# --- catalog ---------------------------------------------------------------------------------------------------------


class CatalogView(_FeaturesView):
    def get(self, request):
        return Response(
            {
                "platform_source": catalog.PLATFORM_SOURCE,
                "platform_commit": catalog.PLATFORM_COMMIT,
                "groups": [
                    {"key": group.key, "label": group.label, "label_ar": group.label_ar} for group in catalog.GROUPS
                ],
                "features": [
                    {
                        "key": feature.key,
                        "group": feature.group,
                        "label": feature.label,
                        "description": feature.description,
                        "requires": list(feature.requires),
                        "released": feature.released,
                        "control": feature.control,
                        "core": feature.core,
                        "gated_since": feature.gated_since,
                        "choosable": feature.released and not feature.control,
                    }
                    for feature in catalog.FEATURES
                ],
            }
        )


# --- packages --------------------------------------------------------------------------------------------------------


def _choices(user, permission: str = PERMISSION):
    return ChosenPackage.objects.for_user(user, permission)


def _package_data(request, package: Package, *, detail: bool = False) -> dict:
    data = dict(PackageSerializer(package).data)
    chosen = _choices(request.user).filter(package=package)
    data["clients"] = chosen.count()
    data["outdated"] = chosen.filter(package_version__lt=package.version).count()
    if detail:
        reader = _client_reader(request.user)
        data["clients_visible"] = reader is not None
        data["outdated_clients"] = [
            {
                "client": str(choice.client_id),
                "name": choice.client.name,
                "slug": choice.client.slug,
                "status": choice.client.status,
                "package_version": choice.package_version,
                "chosen_at": choice.chosen_at,
                "version": choice.version,
            }
            for choice in services.outdated(package, request.user, reader)
        ]
    return data


class _PackageView(_FeaturesView):
    def _package(self, request, pk) -> Package:
        package = Package.objects.for_user(request.user, PERMISSION).filter(pk=pk).first()
        if package is None:
            raise NotFound
        return package

    def _write(self, request, pk, call):
        package = self._package(request, pk)
        try:
            return call(package)
        except StaleVersion as exc:  # show the package as it is now
            current = _package_data(request, self._package(request, pk), detail=True)
            exc.extra = {"version": current["version"], "current": current}
            raise


class PackageListView(_PackageView):
    def get(self, request):
        rows = Package.objects.for_user(request.user, PERMISSION)
        archived = request.query_params.get("archived", "false")
        if archived not in ("true", "false", "all"):
            raise ValidationError({"archived": ["true, false or all."]})
        if archived != "all":
            rows = rows.filter(archived_at__isnull=archived == "false")
        return Response({"results": [_package_data(request, package) for package in rows[:200]]})

    def post(self, request):
        data = _valid(PackageCreateSerializer, request)
        package = services.create_package(request.user, request=request._request, **data)
        return Response(_package_data(request, package, detail=True), status=status.HTTP_201_CREATED)


class PackageDetailView(_PackageView):
    def get(self, request, pk):
        return Response(_package_data(request, self._package(request, pk), detail=True))

    def patch(self, request, pk):
        data = _valid(PackageEditSerializer, request)
        version = data.pop("version", None)
        self._write(
            request,
            pk,
            lambda package: services.edit_package(
                request.user, package, changes=data, version=version, request=request._request
            ),
        )
        return Response(_package_data(request, self._package(request, pk), detail=True))


class PackageArchiveView(_PackageView):
    restore = False

    def post(self, request, pk):
        data = _valid(VersionSerializer, request)
        call = services.restore_package if self.restore else services.archive_package
        self._write(
            request,
            pk,
            lambda package: call(request.user, package, version=data.get("version"), request=request._request),
        )
        return Response(_package_data(request, self._package(request, pk), detail=True))


class PackageRestoreView(PackageArchiveView):
    restore = True


# --- a client's chosen package ---------------------------------------------------------------------------------------


def _delivery(user, client: Client, choice: ChosenPackage | None, permission: str) -> dict:
    """Whether the chosen set is the one the client's servers confirmed: its newest confirmed features file, without
    ``suspended_mode``, which a suspension adds and no person chooses."""
    files = FeatureFile.objects.for_user(user, permission).filter(client=client, state=FeatureFile.State.CONFIRMED)
    file = files.defer("content").order_by("-version").first()
    if file is None:
        state = NOTHING
    else:
        confirmed = set(file.enabled) - {"suspended_mode"}
        state = CURRENT if choice is not None and confirmed == set(choice.features) else OTHER
    return {
        "delivered": state == CURRENT,
        "delivery": state,
        "confirmed_file": None if file is None else {"id": str(file.pk), "version": file.version},
        "note": DELIVERY_NOTES[state],
    }


def _choice_data(request, client: Client, permission: str = PERMISSION) -> dict:
    choice = _choices(request.user, permission).filter(client=client).select_related("package").first()
    chosen = None
    if choice is not None:
        package = choice.package
        chosen = {
            "package": None
            if package is None
            else {
                "id": str(package.pk),
                "name": package.name,
                "version": package.version,
                "archived": package.archived_at is not None,
            },
            "package_version": choice.package_version,
            "custom": package is None,
            "outdated": services.is_outdated(choice),
            # the set is exactly the package's current set: only then may a screen name the package next to it
            "matches_package": services.matches_package(choice),
            "features": list(choice.features),
            "reason": choice.reason,
            "chosen_at": choice.chosen_at,
        }
    return {
        "client": str(client.pk),
        "version": choice.version if choice else 0,
        "chosen_package": chosen,
        **_delivery(request.user, client, choice, permission),
    }


class _ClientPackageView(APIView):
    def get_permissions(self):
        return [IsAuthenticated(), _Holds(PERMISSION), _Holds(*CLIENT_READERS)]

    def _client(self, request, pk) -> Client:
        reader = _client_reader(request.user) or CLIENT_READERS[0]
        client = Client.objects.for_user(request.user, reader).filter(pk=pk).first()
        if client is None:
            raise NotFound
        return client

    def _write(self, request, pk, call):
        client = self._client(request, pk)
        try:
            call(client)
        except StaleVersion as exc:
            current = _choice_data(request, client)
            exc.extra = {"version": current["version"], "current": current}
            raise
        return Response(_choice_data(request, client))


class ClientPackageView(_ClientPackageView):
    def get(self, request, pk):
        return Response(_choice_data(request, self._client(request, pk)))

    def post(self, request, pk):
        data = _valid(ChooseSerializer, request)
        return self._write(
            request,
            pk,
            lambda client: services.choose(
                request.user,
                client,
                package_id=data.get("package"),
                features=data.get("features"),
                reason=data["reason"],
                version=data.get("version"),
                request=request._request,
            ),
        )


class ClientPackageReapplyView(_ClientPackageView):
    def post(self, request, pk):
        data = _valid(ReapplySerializer, request)
        return self._write(
            request,
            pk,
            lambda client: services.reapply(
                request.user, client, reason=data["reason"], version=data.get("version"), request=request._request
            ),
        )


# --- the signer (decision 36): ask for a signing, cancel one (Owner), read requests and files -------------------------
# | ``/api/clients/<id>/features/sign/`` | the chosen set a signing would sign, and its version (``features.sign``) |
#   ask the signer to sign the chosen set (``features.sign``, step-up) |
# | ``/api/clients/<id>/features/requests/``, ``files/`` | the client's signing requests and signed files | |
# | ``/api/features/requests/<id>/`` | one signing request | |
# | ``/api/features/requests/<id>/cancel/`` | | cancel it while it waits or is held (Owner, step-up) |
# Reading needs ``features.manage`` or ``features.sign`` and a client reader. No route returns a file's bytes.


def _signer_reader(user) -> str:
    held = rbac.effective_permissions(user)
    return signing.reader_permission(held) or READERS[0]


def _requests_data(request, rows, *, many: bool = False):
    """Requests as the screens show them: with ``removed`` (what a hold removes, as the signer told the Owners: its
    ``features.hold_started`` event) and ``hold_ends_at`` (the serializer). One query for the events of every row."""
    items = list(rows) if many else [rows]
    held = [str(row.pk) for row in items if row.hold_started_at is not None]
    removed: dict[str, list[str]] = {}
    if held:
        events = (
            SignEvent.objects.for_user(request.user, _signer_reader(request.user))
            .filter(action=SignEvent.Action.HOLD_STARTED, details__request_id__in=held)
            .order_by("created_at")
        )
        for event in events:  # oldest first: a hold started again (new content) wins
            removed[str(event.details.get("request_id"))] = list(event.details.get("removed") or [])
    data = SigningRequestSerializer(items, many=True, context={"removed": removed}).data
    return data if many else data[0]


class _ClientSignerView(_ClientPackageView):
    def get_permissions(self):
        return [IsAuthenticated(), _Holds(*READERS), _Holds(*CLIENT_READERS)]


class ClientSignView(_ClientSignerView):
    def get_permissions(self):
        return [IsAuthenticated(), _Holds(SIGN), _Holds(*CLIENT_READERS)]

    def get(self, request, pk):
        """What a signing would sign now: the client's chosen set and the version the request must name. A holder of
        ``features.sign`` without ``features.manage`` reads it here (the sign dialog shows it before asking)."""
        return Response(_choice_data(request, self._client(request, pk), SIGN))

    def post(self, request, pk):
        data = _valid(SignSerializer, request)
        client = self._client(request, pk)
        try:
            row = signing.request_signing(
                request.user, client, reason=data["reason"], version=data.get("version"), request=request._request
            )
        except StaleVersion as exc:
            current = _choice_data(request, client, SIGN) if _client_reader(request.user) else {}
            exc.extra = {"version": current.get("version", 0), "current": current}
            raise
        return Response(_requests_data(request, row), status=status.HTTP_202_ACCEPTED)


class ClientRequestsView(_ClientSignerView):
    def get(self, request, pk):
        client = self._client(request, pk)
        rows = SigningRequest.objects.for_user(request.user, _signer_reader(request.user)).filter(client=client)
        return Response({"results": _requests_data(request, rows.select_related("requested_by")[:100], many=True)})


class ClientFilesView(_ClientSignerView):
    def get(self, request, pk):
        client = self._client(request, pk)
        rows = FeatureFile.objects.for_user(request.user, _signer_reader(request.user)).filter(client=client)
        rows = rows.select_related("package", "request")[:100]
        return Response({"results": FeatureFileSerializer(rows, many=True).data})


class _RequestView(APIView):
    def get_permissions(self):
        return [IsAuthenticated(), _Holds(*READERS), _Holds(*CLIENT_READERS)]

    def _request_row(self, request, pk) -> SigningRequest:
        reader = _client_reader(request.user) or CLIENT_READERS[0]
        clients = Client.objects.for_user(request.user, reader).values("pk")
        row = (
            SigningRequest.objects.for_user(request.user, _signer_reader(request.user))
            .filter(pk=pk, client__in=clients)
            .select_related("requested_by")
            .first()
        )
        if row is None:
            raise NotFound
        return row


class RequestDetailView(_RequestView):
    def get(self, request, pk):
        return Response(_requests_data(request, self._request_row(request, pk)))


class RequestCancelView(_RequestView):
    def get_permissions(self):
        return [IsAuthenticated()]  # Owner only: checked by the service, under its locks (403 owner_required)

    def post(self, request, pk):
        _valid(CancelSerializer, request)
        # guard: unscoped-ok: the request named in the URL; the service refuses anyone but an Owner (403, audited)
        row = SigningRequest.objects.filter(pk=pk).first()
        if row is None:
            raise NotFound
        row = signing.cancel(request.user, row, request=request._request)
        return Response(_requests_data(request, row))


# --- the "Powered by Khatwa" switch -----------------------------------------------------------------------------------
# | ``/api/clients/<id>/features/powered-by/`` | the switch and the client's version (``features.manage`` or
#   ``features.sign``) | switch it (``features.sign``, step-up) | Each needs a client reader too.


def _powered_by_data(client: Client) -> dict:
    return {"client": str(client.pk), "powered_by_khatwa": client.powered_by_khatwa, "version": client.version}


class ClientPoweredByView(_ClientSignerView):
    def get_permissions(self):
        if self.request.method == "POST":
            return [IsAuthenticated(), _Holds(SIGN), _Holds(*CLIENT_READERS)]
        return super().get_permissions()

    def get(self, request, pk):
        return Response(_powered_by_data(self._client(request, pk)))

    def post(self, request, pk):
        data = _valid(PoweredBySerializer, request)
        client = self._client(request, pk)
        try:
            client = services.set_powered_by(
                request.user,
                client,
                shown=data["powered_by_khatwa"],
                reason=data["reason"],
                version=data.get("version"),
                request=request._request,
            )
        except StaleVersion as exc:
            current = _powered_by_data(self._client(request, pk))
            exc.extra = {"version": current["version"], "current": current}
            raise
        return Response(_powered_by_data(client))


# --- GAP 7: move a client from the Mac key to the panel's key (design/signer.md §6.6) ---------------------------------
# | ``/api/clients/<id>/features/mac-rotation/check/`` | | verify an uploaded Mac rotation; nothing stored |
# | ``/api/clients/<id>/features/mac-rotation/`` | the client's uploaded rotations | store it and ask the signer |
# The writes: an Owner with ``features.sign`` and a client reader, checked before the upload is read (403 first); the
# request takes a fresh step-up (purpose ``features.mac_rotation``). No route returns a rotation's bytes.


class _Owner(BasePermission):
    message = "Only an Owner can move a client to the panel's key."
    code = "owner_required"

    def has_permission(self, request, view):
        return rbac.is_owner(request.user)


class _MacRotationWrite(_ClientPackageView):
    def get_permissions(self):
        return [IsAuthenticated(), _Holds(SIGN), _Holds(*CLIENT_READERS), _Owner()]


class ClientMacRotationCheckView(_MacRotationWrite):
    def post(self, request, pk):
        client = self._client(request, pk)
        data = _valid(MacRotationCheckSerializer, request)
        return Response(signing.check_mac_rotation(request.user, client, rotation=data["rotation"], request=request))


class ClientMacRotationView(_MacRotationWrite):
    def get_permissions(self):
        if self.request.method == "GET":
            return [IsAuthenticated(), _Holds(*READERS), _Holds(*CLIENT_READERS)]
        return super().get_permissions()

    def get(self, request, pk):
        client = self._client(request, pk)
        rows = MacRotation.objects.for_user(request.user, _signer_reader(request.user)).filter(client=client)
        return Response({"results": MacRotationSerializer(rows.select_related("uploaded_by")[:50], many=True).data})

    def post(self, request, pk):
        client = self._client(request, pk)
        data = _valid(MacRotationRequestSerializer, request)
        row = signing.request_mac_rotation(
            request.user, client, rotation=data["rotation"], reason=data["reason"], request=request._request
        )
        return Response(MacRotationSerializer(row).data, status=status.HTTP_202_ACCEPTED)


# --- suspension (design/phase-3.md §4; PR 3i) -------------------------------------------------------------------------


class _ClientSuspendView(APIView):
    """``clients.suspend`` and a client reader. The answer is the request and the client's new status and version; the
    screen then reads ``/api/clients/<id>/suspension/`` for the state."""

    def get_permissions(self):
        return [IsAuthenticated(), _Holds(suspension.PERMISSION), _Holds(*CLIENT_READERS)]

    def _act(self, request, pk, action):
        data = _valid(SuspendSerializer, request)
        reader = _client_reader(request.user) or CLIENT_READERS[0]
        client = Client.objects.for_user(request.user, reader).filter(pk=pk).first()
        if client is None:
            raise NotFound
        try:
            row = action(request.user, client, reason=data["reason"], version=data.get("version"),
                         request=request._request)  # fmt: skip
        except StaleVersion as exc:
            current = Client.objects.for_user(request.user, reader).filter(pk=pk).values("version", "status").first()
            exc.extra = {"version": (current or {}).get("version", 0), "current": current or {}}
            raise
        client = Client.objects.for_user(request.user, reader).get(pk=pk)
        return Response(
            {
                "client": {"id": str(client.pk), "status": client.status, "version": client.version},
                "request": {"id": str(row.pk), "kind": row.kind, "state": row.state},
            },
            status=status.HTTP_202_ACCEPTED,
        )


class ClientSuspendView(_ClientSuspendView):
    def post(self, request, pk):
        return self._act(request, pk, suspension.suspend)


class ClientUnsuspendView(_ClientSuspendView):
    def post(self, request, pk):
        return self._act(request, pk, suspension.unsuspend)


class ClientSuspendApproveView(APIView):
    """A second Owner approves the client's held suspend now (owner, 17 Dec; ``suspension.approve``): an Owner, a
    client reader, never the one who asked, with a step-up (purpose ``features.suspend_approve``). The Owner rule and
    the rest are the service's, under its locks, so a refusal is audited. The answer is the request; the signer signs
    it at its next run, after it has checked the approval again."""

    def get_permissions(self):
        return [IsAuthenticated(), _Holds(*CLIENT_READERS)]

    def post(self, request, pk):
        data = _valid(ApproveSerializer, request)
        reader = _client_reader(request.user) or CLIENT_READERS[0]
        client = Client.objects.for_user(request.user, reader).filter(pk=pk).first()
        if client is None:
            raise NotFound
        row = suspension.approve(request.user, client, signing_request_id=data["request"],
                                 reason=data.get("reason", ""), request=request._request)  # fmt: skip
        return Response(
            {"request": {"id": str(row.pk), "kind": row.kind, "state": row.state, "approved": True}},
            status=status.HTTP_202_ACCEPTED,
        )
