"""features API (design/phase-3.md §3.3, §3.4). **Record only**: no route signs, writes, sends or offers a features
file. Every route needs ``features.manage`` (decision 27: any role may hold it; no read-only access is given to other
roles, PR 3d's open decision); the client routes also need a client reader. Every write needs a fresh step-up
(purpose ``features.manage``) and names the version it was made on.

| Route | GET | POST | PATCH |
| --- | --- | --- | --- |
| ``/api/features/catalog/`` | the catalog the panel knows, and the platform commit it was copied from | | |
| ``/api/features/packages/`` | packages (``?archived=true|false|all``, default not archived) | create | |
| ``/api/features/packages/<id>/`` | a package, and the clients on an older version of it | | edit |
| ``/api/features/packages/<id>/archive/``, ``restore/`` | | archive, restore | |
| ``/api/clients/<id>/package/`` | the package the client is meant to have (not delivered) | choose | |
| ``/api/clients/<id>/package/reapply/`` | | move it to the package's current version | |
"""

from __future__ import annotations

from rest_framework import status
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from fleet.models import CLIENT_READERS, Client
from rbac import services as rbac

from . import catalog, services, signing
from .exceptions import StaleVersion
from .models import PERMISSION, READERS, SIGN, ChosenPackage, FeatureFile, Package, SigningRequest
from .serializers import (
    CancelSerializer,
    ChooseSerializer,
    FeatureFileSerializer,
    PackageCreateSerializer,
    PackageEditSerializer,
    PackageSerializer,
    ReapplySerializer,
    SigningRequestSerializer,
    SignSerializer,
    VersionSerializer,
)

NOT_DELIVERED = (
    "Chosen package: what this client is meant to have. Not delivered yet: signing and delivery come in PRs 3d and "
    "3h, so the client's server does not run this set."
)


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
                "features": [
                    {
                        "key": feature.key,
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


def _choices(user):
    return ChosenPackage.objects.for_user(user, PERMISSION)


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


def _choice_data(request, client: Client) -> dict:
    choice = _choices(request.user).filter(client=client).select_related("package").first()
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
            "outdated": package is not None and choice.package_version < package.version,
            "features": list(choice.features),
            "reason": choice.reason,
            "chosen_at": choice.chosen_at,
        }
    return {
        "client": str(client.pk),
        "version": choice.version if choice else 0,
        "chosen_package": chosen,
        "delivered": False,
        "note": NOT_DELIVERED,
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
# | ``/api/clients/<id>/features/sign/`` | | ask the signer to sign the chosen set (``features.sign``, step-up) |
# | ``/api/clients/<id>/features/requests/``, ``files/`` | the client's signing requests and signed files | |
# | ``/api/features/requests/<id>/`` | one signing request | |
# | ``/api/features/requests/<id>/cancel/`` | | cancel it while it waits or is held (Owner, step-up) |
# Reading needs ``features.manage`` or ``features.sign`` and a client reader. No route returns a file's bytes.


def _signer_reader(user) -> str:
    held = rbac.effective_permissions(user)
    return signing.reader_permission(held) or READERS[0]


class _ClientSignerView(_ClientPackageView):
    def get_permissions(self):
        return [IsAuthenticated(), _Holds(*READERS), _Holds(*CLIENT_READERS)]


class ClientSignView(_ClientSignerView):
    def get_permissions(self):
        return [IsAuthenticated(), _Holds(SIGN), _Holds(*CLIENT_READERS)]

    def post(self, request, pk):
        data = _valid(SignSerializer, request)
        client = self._client(request, pk)
        try:
            row = signing.request_signing(
                request.user, client, reason=data["reason"], version=data.get("version"), request=request._request
            )
        except StaleVersion as exc:
            current = _choice_data(request, client) if _client_reader(request.user) else {}
            exc.extra = {"version": current.get("version", 0), "current": current}
            raise
        return Response(SigningRequestSerializer(row).data, status=status.HTTP_202_ACCEPTED)


class ClientRequestsView(_ClientSignerView):
    def get(self, request, pk):
        client = self._client(request, pk)
        rows = SigningRequest.objects.for_user(request.user, _signer_reader(request.user)).filter(client=client)
        data = SigningRequestSerializer(rows.select_related("requested_by")[:100], many=True).data
        return Response({"results": data})


class ClientFilesView(_ClientSignerView):
    def get(self, request, pk):
        client = self._client(request, pk)
        rows = FeatureFile.objects.for_user(request.user, _signer_reader(request.user)).filter(client=client)
        return Response({"results": FeatureFileSerializer(rows[:100], many=True).data})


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
        return Response(SigningRequestSerializer(self._request_row(request, pk)).data)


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
        return Response(SigningRequestSerializer(row).data)
