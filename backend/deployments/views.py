"""The deploy API for the deploy screen (PR 3g; design/phase-3.md §5.1).

| Route | GET | POST |
| --- | --- | --- |
| ``/api/clients/<id>/deployments/`` | the client's jobs, newest first | request a job (step-up ``deploy.request``; an
Owner's first deploy of a fresh server with its features file: ``first_gated_file`` and ``confirm``, step-up
``deploy.first_gated``) |
| ``/api/deployments/`` | the newest deployments the reader may see | |
| ``/api/deployments/<id>/`` | one deployment with its parsed steps | |
| ``/api/deployments/<id>/confirm/`` | | the requester confirms, typing the slug (step-up ``deploy.confirm``) |
| ``/api/deployments/<id>/run/`` | | the requester queues the run |
| ``/api/deployments/<id>/cancel/`` | | cancel before the run starts |
| ``/api/deployments/<id>/reconcile/`` | | re-run a lost or unclear one (step-up ``deploy.reconcile``) |
| ``/api/clients/<id>/features/deliveries/`` | the client's features deliveries, servers and days left (PR 3h) | |
| ``/api/features/files/<id>/deliver/`` | | deliver the newest file (step-up ``features.deliver``) |
| ``/api/clients/<id>/suspension/`` | the client's suspension state, "suspension pending" included (PR 3i) | |
| ``/api/clients/<id>/go-live/`` | the client's stage and the live gate's checks (``golive``) | ``uat -> live`` (step-up
``clients.go_live``; refused while the gate is not met: today always, P10) |

Reading needs ``deploy.uat`` or ``deploy.live`` and a client reader; rows are scoped with ``for_user`` and limited to
the clients the reader may see. The client's GET also lists the releases it may receive (``eligible_releases``:
``prechecks.eligible_releases``), for the deploy screen's picker, and the pre-checks' warnings of its servers in service
(``server_warnings``: server id to codes, ``prechecks.server_warnings``), for the deploy dialog. The features delivery
routes need ``features.manage`` or ``features.sign`` (to read) and ``features.sign`` (to deliver), with a client reader.
Nothing here returns deploy.sh's output, a features file's bytes or the installer's output. The suspension route
needs a client reader only: the status badge and the suspend dialog read it (the actions are ``features``' suspend and
unsuspend)."""

from __future__ import annotations

from rest_framework import status
from rest_framework.exceptions import NotFound
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from core.security import constant_time_equals
from features import services as features_services
from features.models import FeatureFile, SigningRequest, hold_minutes
from fleet.models import CLIENT_READERS, Client
from rbac import services as rbac

from . import delivery, golive, prechecks, services, suspension
from .exceptions import StaleVersion
from .models import DEPLOY_READERS, FEATURES_READERS, DeployJob, Deployment, DeploymentStep, FeatureDelivery
from .serializers import (
    ConfirmSerializer,
    DeliverySerializer,
    DeploymentSerializer,
    EligibleReleaseSerializer,
    EmptySerializer,
    GoLiveSerializer,
    JobSerializer,
    RequestSerializer,
    StepSerializer,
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


def _readers(user) -> tuple[str, str]:
    held = rbac.effective_permissions(user)
    deploy = next((key for key in DEPLOY_READERS if key in held), DEPLOY_READERS[0])
    return deploy, next((key for key in CLIENT_READERS if key in held), CLIENT_READERS[0])


def _clients(user):
    return Client.objects.for_user(user, _readers(user)[1])


def _deployments(user):
    return (
        Deployment.objects.for_user(user, _readers(user)[0])
        .filter(client__in=_clients(user).values("pk"))
        .select_related("server", "release", "client", "job__requested_by")
    )


def _job_data(user, jobs) -> list[dict]:
    """Each job with its deployments, both read through ``for_user``."""
    rows = list(_deployments(user).filter(job__in=[job.pk for job in jobs]))
    return [
        {**JobSerializer(job).data, "deployments": DeploymentSerializer([r for r in rows if r.job_id == job.pk],
                                                                         many=True).data}
        for job in jobs
    ]  # fmt: skip


class _View(APIView):
    def get_permissions(self):
        return [IsAuthenticated(), _Holds(*DEPLOY_READERS), _Holds(*CLIENT_READERS)]


class ClientJobsView(_View):
    def _client(self, request, pk) -> Client:
        client = _clients(request.user).filter(pk=pk).first()
        if client is None:
            raise NotFound
        return client

    def get(self, request, pk):
        client = self._client(request, pk)
        jobs = DeployJob.objects.for_user(request.user, _readers(request.user)[0]).filter(client=client)
        jobs = list(jobs.select_related("release", "requested_by")[:50])
        releases = EligibleReleaseSerializer(prechecks.eligible_releases(client), many=True).data
        warnings = prechecks.server_warnings(client)
        return Response(
            {"results": _job_data(request.user, jobs), "eligible_releases": releases, "server_warnings": warnings}
        )

    def post(self, request, pk):
        data = _valid(RequestSerializer, request)
        client = self._client(request, pk)
        job = services.request(
            request.user, client, release_id=data["release"], server_ids=data["servers"], reason=data["reason"],
            first_gated_file_id=data.get("first_gated_file"), confirm_slug=data.get("confirm", ""),
            request=request._request,
        )  # fmt: skip
        return Response(_job_data(request.user, [job])[0], status=status.HTTP_202_ACCEPTED)


class DeploymentListView(_View):
    def get(self, request):
        rows = _deployments(request.user)[:100]
        return Response({"results": DeploymentSerializer(rows, many=True).data})


class _One(_View):
    def _row(self, request, pk) -> Deployment:
        row = _deployments(request.user).filter(pk=pk).first()
        if row is None:
            raise NotFound
        return row

    def _answer(self, request, pk, code=status.HTTP_200_OK):
        row = _deployments(request.user).get(pk=pk)
        steps = DeploymentStep.objects.for_user(request.user, _readers(request.user)[0]).filter(deployment=row)
        data = {**DeploymentSerializer(row).data, "steps": StepSerializer(steps, many=True).data}
        return Response(data, status=code)


class DeploymentDetailView(_One):
    def get(self, request, pk):
        self._row(request, pk)
        return self._answer(request, pk)


class ConfirmView(_One):
    def post(self, request, pk):
        data = _valid(ConfirmSerializer, request)
        services.confirm(request.user, self._row(request, pk), confirm_slug=data["confirm"], request=request._request)
        return self._answer(request, pk)


class RunView(_One):
    def post(self, request, pk):
        _valid(EmptySerializer, request)
        services.run(request.user, self._row(request, pk), request=request._request)
        return self._answer(request, pk, status.HTTP_202_ACCEPTED)


class CancelView(_One):
    def post(self, request, pk):
        _valid(EmptySerializer, request)
        services.cancel(request.user, self._row(request, pk), request=request._request)
        return self._answer(request, pk)


class ReconcileView(_One):
    def post(self, request, pk):
        _valid(EmptySerializer, request)
        row = services.reconcile(request.user, self._row(request, pk), request=request._request)
        return self._answer(request, row.pk, status.HTTP_202_ACCEPTED)


# --- features delivery (PR 3h) ----------------------------------------------------------------------------------------


def _features_reader(user) -> str:
    held = rbac.effective_permissions(user)
    return next((key for key in FEATURES_READERS if key in held), FEATURES_READERS[0])


def _reported(server_id) -> dict | None:
    reported = delivery.reported_features(server_id)
    if reported is None:
        return None
    return {
        "version": reported.version,
        "valid": reported.valid,
        "expires_at": reported.expires_at,
        "days_left": delivery.days_left(reported.expires_at),
        "suspended": reported.suspended,
    }


class _FeaturesView(APIView):
    def get_permissions(self):
        return [IsAuthenticated(), _Holds(*FEATURES_READERS), _Holds(*CLIENT_READERS)]

    def _client(self, request, pk) -> Client:
        client = _clients(request.user).filter(pk=pk).first()
        if client is None:
            raise NotFound
        return client

    def _deliveries(self, request, client: Client):
        rows = FeatureDelivery.objects.for_user(request.user, _features_reader(request.user)).filter(client=client)
        return rows.select_related("server", "requested_by")


class ClientDeliveriesView(_FeaturesView):
    def get(self, request, pk):
        client = self._client(request, pk)
        rows = list(self._deliveries(request, client)[:200])
        files = FeatureFile.objects.for_user(request.user, _features_reader(request.user)).filter(client=client)
        confirmed = files.filter(state=FeatureFile.State.CONFIRMED).order_by("-version").first()
        servers = delivery.in_service(client.pk).order_by("label")  # labels only, of a client the reader may see
        stranded = delivery.on_mac_key(client.pk)  # GAP 7: still on the Mac key after a partly confirmed move
        return Response(
            {
                "servers": [
                    {"id": str(server.pk), "label": server.label, "status": server.status,
                     "reported": _reported(server.pk), "on_mac_key": server.pk in stranded}
                    for server in servers
                ],
                "confirmed": None
                if confirmed is None
                else {
                    "file": str(confirmed.pk),
                    "version": confirmed.version,
                    "expires_at": confirmed.expires_at,
                    "days_left": delivery.days_left(confirmed.expires_at),
                },
                "results": DeliverySerializer(rows, many=True).data,
            }
        )  # fmt: skip


class FileDeliverView(_FeaturesView):
    def get_permissions(self):
        return [IsAuthenticated(), _Holds(delivery.SIGN), _Holds(*CLIENT_READERS)]

    def post(self, request, pk):
        _valid(EmptySerializer, request)
        clients = _clients(request.user).values("pk")
        file = FeatureFile.objects.for_user(request.user, delivery.SIGN).filter(pk=pk, client__in=clients).first()
        if file is None:
            raise NotFound
        rows = delivery.request(request.user, file, request=request._request)
        ids = [row.pk for row in rows]
        answer = self._deliveries(request, file.client).filter(pk__in=ids)
        return Response({"results": DeliverySerializer(answer, many=True).data}, status=status.HTTP_202_ACCEPTED)


# --- the suspension's state (PR 3i; design/phase-3.md §4.4) ---------------------------------------------------------


class ClientSuspensionView(APIView):
    """What the status badge and the suspend dialog show: the state (``deployments.suspension``), the last suspend or
    un-suspend (kind, state, refusal, the end of its hold), its file's version and state, how many servers in service
    installed it, which ones report the other state, and whether the client has a set to sign and a support group link
    (only whether it is set: never the link). Never a reason, a person, a file's bytes or a key."""

    def get_permissions(self):
        return [IsAuthenticated(), _Holds(*CLIENT_READERS)]

    def get(self, request, pk):
        client = _clients(request.user).filter(pk=pk).first()
        if client is None:
            raise NotFound
        state = suspension.state_of(client)
        row, file = state.request, state.file
        undecided = (SigningRequest.State.PENDING, SigningRequest.State.HELD)
        return Response(
            {
                "client": str(client.pk),
                "status": client.status,
                "version": client.version,
                "state": state.state,
                "request": None
                if row is None
                else {
                    "id": str(row.pk),
                    "kind": row.kind,
                    "state": row.state,
                    "refusal": row.refusal,
                    "created_at": row.created_at,
                    "hold_ends_at": suspension.hold_ends_at(row),
                    # for the held suspend's buttons: whether this person asked for it (never who did), and whether a
                    # second Owner approved this hold (the signer then signs it at its next run, after checking again)
                    "requested_by_me": row.requested_by_id is not None and row.requested_by_id == request.user.pk,
                    "approved": row.approved_by_id is not None
                    and constant_time_equals(row.approved_hold_seal, row.hold_seal),
                },
                "file": None if file is None else {"version": file.version, "state": file.state},
                "confirmed_version": state.confirmed_version,
                "servers": state.servers,
                "servers_installed": state.servers_installed,
                "servers_reporting": state.servers_reporting,
                "servers_disagreeing": state.servers_disagreeing,
                "waiting": row is not None and row.state in undecided,
                "has_set": features_services.current_features(client) is not None,
                "support_link_set": bool(client.support_whatsapp_url),
                # how long a suspend is held (FEATURES_SUSPEND_HOLD_MINUTES), for the suspend dialog's words
                "suspend_hold_minutes": hold_minutes(SigningRequest.Kind.SUSPEND),
            }
        )


# --- the client's stage: the live gate and uat -> live (deployments.golive) ------------------------------------------


class ClientGoLiveView(APIView):
    """GET: the stage, the client's version, the live gate's checks (key, label, pass, reason) and whether Back to UAT
    is allowed (never), for every client reader. POST: ``uat -> live`` with ``clients.manage`` (the service checks it
    again, with the version, the typed slug, the gate and a step-up). The answer is the client's new stage and
    version."""

    def get_permissions(self):
        if self.request.method == "POST":
            return [IsAuthenticated(), _Holds(golive.PERMISSION)]
        return [IsAuthenticated(), _Holds(*CLIENT_READERS)]

    def get(self, request, pk):
        client = _clients(request.user).filter(pk=pk).first()
        if client is None:
            raise NotFound
        return Response(golive.state(request.user, client))

    def post(self, request, pk):
        data = _valid(GoLiveSerializer, request)
        client = _clients(request.user).filter(pk=pk).first()
        if client is None:
            raise NotFound
        try:
            client = golive.go_live(request.user, client, version=data.get("version"), confirm_slug=data["confirm"],
                                    request=request._request)  # fmt: skip
        except StaleVersion as exc:
            current = _clients(request.user).filter(pk=pk).values("version", "stage").first()
            exc.extra = {"version": (current or {}).get("version", 0), "current": current or {}}
            raise
        return Response({"client": {"id": str(client.pk), "stage": client.stage, "version": client.version}})
