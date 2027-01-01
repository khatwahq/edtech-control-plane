"""releases API (SECURITY_AND_PERMISSIONS.md §6.2b). Default authentication and ``IsAuthenticated``, narrowed by
catalog permissions per method; every queryset comes from ``for_user(user, permission)``. Releases are never deleted:
there is no DELETE route.

| Route | GET | POST |
| --- | --- | --- |
| ``/api/releases/`` | releases.view or releases.manage | |
| ``/api/releases/<id>/`` | releases.view or releases.manage | |
| ``/api/releases/poll/`` | releases.view or releases.manage (poll state) | releases.manage (poll; 60 s cooldown) |
| ``/api/releases/<id>/withdraw/``, ``restore/`` | | releases.manage (with ``version``) |
| ``/api/releases/<id>/mirror/`` | | releases.manage ("Mirror now": queues the GHCR mirror on the worker; 202) |
| ``/api/releases/<id>/rebuilds/`` | releases.view or releases.manage (a client's rebuilds: GAP 8b) | |
| ``/api/releases/<id>/rebuilds/<r>/accept/`` | | an Owner, step-up ``releases.accept_rebuild`` (with ``version``) |

A withdraw or restore names the ``version`` it was made on: missing, 428 ``version_required``; stale, 409
``stale_version`` with the current ``version`` and state (``current``).

List filters: ``prerelease``, ``withdrawn``, ``integrity_alert`` and ``ready`` (``true`` or ``false``), and ``search``
(in the tag). ``ready`` is the deploy pre-checks' own rule (``releases.readiness``). ``clients_count`` is in the two GET
answers only, and only for someone who also reads servers.
"""

from __future__ import annotations

from django.db.models import Count
from rest_framework import status
from rest_framework.exceptions import NotFound
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import SAFE_METHODS, BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from fleet.models import DELIVERY_STATUSES, SERVER_READERS, Client, Server
from rbac import services as rbac

from . import mirroring, readiness, rebuilds, services
from . import serializers as s
from .exceptions import StaleVersion
from .models import RELEASE_READERS, Release, ReleasePollState, ReleaseRebuild


class Pages(PageNumberPagination):
    page_size = 50
    page_size_query_param = "page_size"
    max_page_size = 200


def _valid(serializer_class, request) -> dict:
    serializer = serializer_class(data=request.data)
    serializer.is_valid(raise_exception=True)
    return dict(serializer.validated_data)


def _reader_key(user) -> str:
    held = rbac.effective_permissions(user)
    return next((key for key in RELEASE_READERS if key in held), RELEASE_READERS[0])


def _flag(params, name: str) -> bool | None:
    from rest_framework.exceptions import ValidationError

    value = params.get(name)
    if value in (None, ""):
        return None
    if value not in ("true", "false"):
        raise ValidationError({name: ["true or false."]})
    return value == "true"


def _clients_context(user, releases) -> dict:
    """``{"clients": {release id: how many clients run it}}``, or ``{}`` for someone who may not read servers."""
    held = rbac.effective_permissions(user)
    key = next((key for key in SERVER_READERS if key in held), None)
    if key is None:
        return {}
    servers = Server.objects.for_user(user, key).filter(
        installed_release__in=[release.pk for release in releases], status__in=DELIVERY_STATUSES, archived_at=None
    )
    servers = servers.exclude(client__status=Client.Status.ARCHIVED).order_by().values("installed_release")
    counts = servers.annotate(clients=Count("client", distinct=True))
    return {"clients": dict(counts.values_list("installed_release", "clients"))}


class HoldsAny(BasePermission):
    """Narrows ``IsAuthenticated``: the user holds one of ``keys`` now (the service decides again under locks)."""

    def __init__(self, *keys: str):
        self.keys = keys

    def has_permission(self, request, view):
        held = rbac.effective_permissions(request.user)
        return any(key in held for key in self.keys)


class _ReleasesView(APIView):
    def get_permissions(self):
        if self.request.method in SAFE_METHODS:
            return [IsAuthenticated(), HoldsAny(*RELEASE_READERS)]
        return [IsAuthenticated(), HoldsAny("releases.manage")]

    def _release(self, request, pk, key: str | None = None) -> Release:
        release = Release.objects.for_user(request.user, key or _reader_key(request.user)).filter(pk=pk).first()
        if release is None:
            raise NotFound
        return release


class ReleaseListView(_ReleasesView):
    def get(self, request):
        params = request.query_params
        releases = Release.objects.for_user(request.user, _reader_key(request.user))
        for name in ("prerelease", "withdrawn", "integrity_alert"):
            value = _flag(params, name)
            if value is not None:
                releases = releases.filter(**{name: value})
        if search := params.get("search", "").strip()[:64]:
            releases = releases.filter(tag__icontains=search)
        if (ready := _flag(params, "ready")) is not None:  # the rule itself decides, not a second copy of it in SQL
            reasons = readiness.not_ready_reasons(releases.defer("release_json", "release_json_sig"))
            releases = releases.filter(pk__in=[pk for pk, reason in reasons.items() if (not reason) == ready])
        paginator = Pages()
        page = paginator.paginate_queryset(releases, request, view=self)
        context = {"not_ready": readiness.not_ready_reasons(page), **_clients_context(request.user, page)}
        return paginator.get_paginated_response(s.ReleaseSerializer(page, many=True, context=context).data)


class ReleaseDetailView(_ReleasesView):
    def get(self, request, pk):
        release = self._release(request, pk)
        return Response(s.ReleaseSerializer(release, context=_clients_context(request.user, [release])).data)


class PollView(_ReleasesView):
    def _state(self, request) -> dict:
        state = ReleasePollState.objects.for_user(request.user, _reader_key(request.user)).filter(pk=1).first()
        return s.PollStateSerializer(state or ReleasePollState()).data

    def get(self, request):
        return Response(self._state(request))

    def post(self, request):
        _valid(s.EmptySerializer, request)
        outcome = services.poll(request.user, request=request._request)
        return Response({**outcome.as_details(), "state": self._state(request)})


class WithdrawView(_ReleasesView):
    withdraw = True

    def post(self, request, pk):
        version = _valid(s.VersionSerializer, request).get("version")
        release = self._release(request, pk, "releases.manage")
        action = services.withdraw if self.withdraw else services.restore
        try:
            release = action(request.user, release, version=version, request=request._request)
        except StaleVersion as exc:  # the actor passed every check: show them the release as it is now
            data = s.ReleaseSerializer(self._release(request, pk, "releases.manage")).data
            exc.extra = {"version": data["version"], "current": data}
            raise
        return Response(s.ReleaseSerializer(release).data)


class RestoreView(WithdrawView):
    withdraw = False


class MirrorView(_ReleasesView):
    """Asks the worker to mirror the release's images into the registry (decision 34). The run itself is audited and
    alerts on its own; this answer says only that it was queued (the release with ``mirror_queued_at`` set: the page
    then reads the release again while the run is queued or under way, for its progress and its result)."""

    def post(self, request, pk):
        _valid(s.EmptySerializer, request)
        release = self._release(request, pk, "releases.manage")
        release = mirroring.request_mirror(request.user, release, request=request._request)
        return Response({"queued": True, "release": s.ReleaseSerializer(release).data}, status=status.HTTP_202_ACCEPTED)


class RebuildListView(_ReleasesView):
    """The release's client rebuilds (GAP 8b), newest first."""

    def get(self, request, pk):
        release = self._release(request, pk)
        key = _reader_key(request.user)
        rows = (
            ReleaseRebuild.objects.for_user(request.user, key)
            .filter(release=release)
            .select_related("accepted_by")
            .order_by("-created_at", "-number")
        )
        return Response(s.ReleaseRebuildSerializer(rows[:100], many=True).data)


class RebuildAcceptView(_ReleasesView):
    """An Owner accepts a pending rebuild (releases.rebuilds.accept decides: Owner, step-up, version, state)."""

    def get_permissions(self):
        return [IsAuthenticated(), HoldsAny(*RELEASE_READERS)]

    def post(self, request, pk, rebuild):
        version = _valid(s.VersionSerializer, request).get("version")
        release = self._release(request, pk)
        try:
            row = rebuilds.accept(request.user, release, rebuild, version=version, request=request._request)
        except StaleVersion as exc:  # show the rebuild as it is now
            current = (
                ReleaseRebuild.objects.for_user(request.user, _reader_key(request.user)).filter(pk=rebuild).first()
            )
            if current is not None:
                data = s.ReleaseRebuildSerializer(current).data
                exc.extra = {"version": data["version"], "current": data}
            raise
        return Response(s.ReleaseRebuildSerializer(row).data)
