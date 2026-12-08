"""The deploy API for the deploy screen (PR 3g; design/phase-3.md §5.1).

| Route | GET | POST |
| --- | --- | --- |
| ``/api/clients/<id>/deployments/`` | the client's jobs, newest first | request a job (step-up ``deploy.request``) |
| ``/api/deployments/`` | the newest deployments the reader may see | |
| ``/api/deployments/<id>/`` | one deployment with its parsed steps | |
| ``/api/deployments/<id>/confirm/`` | | the requester confirms, typing the slug (step-up ``deploy.confirm``) |
| ``/api/deployments/<id>/run/`` | | the requester queues the run |
| ``/api/deployments/<id>/cancel/`` | | cancel before the run starts |
| ``/api/deployments/<id>/reconcile/`` | | re-run a lost or unclear one (step-up ``deploy.reconcile``) |

Reading needs ``deploy.uat`` or ``deploy.live`` and a client reader; rows are scoped with ``for_user`` and limited to
the clients the reader may see. The client's GET also lists the releases it may receive (``eligible_releases``:
``prechecks.eligible_releases``), for the deploy screen's picker. Nothing here returns deploy.sh's output."""

from __future__ import annotations

from rest_framework import status
from rest_framework.exceptions import NotFound
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from fleet.models import CLIENT_READERS, Client
from rbac import services as rbac

from . import prechecks, services
from .models import DEPLOY_READERS, DeployJob, Deployment, DeploymentStep
from .serializers import (
    ConfirmSerializer,
    DeploymentSerializer,
    EligibleReleaseSerializer,
    EmptySerializer,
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
        return Response({"results": _job_data(request.user, jobs), "eligible_releases": releases})

    def post(self, request, pk):
        data = _valid(RequestSerializer, request)
        client = self._client(request, pk)
        job = services.request(
            request.user, client, release_id=data["release"], server_ids=data["servers"], reason=data["reason"],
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
