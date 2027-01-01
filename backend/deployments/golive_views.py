"""The go-live API (``deployments.golive``).

| Route | GET | POST |
| --- | --- | --- |
| ``/api/clients/<id>/go-live/`` | the checklist, and the record once live (a client reader) | asks to go live (202):
``clients.go_live`` + client and server readers, step-up ``clients.go_live``, the slug typed, the UAT sign-off |
| ``/api/clients/<id>/go-live/check/`` | | asks every server whether it can be marked Live (202; read only there):
``clients.go_live`` + client and server readers, no step-up; the answers are in ``server_checks`` of the first route |
| ``/api/clients/<id>/go-live/record/`` | | records a go-live that was done by hand (200): an Owner, step-up
``clients.go_live``, the slug typed, the real day, the UAT sign-off and a reason |
"""

from __future__ import annotations

from rest_framework import serializers
from rest_framework.exceptions import NotFound
from rest_framework.permissions import SAFE_METHODS, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from fleet.models import CLIENT_READERS, Client
from rbac import services as rbac

from . import golive, purge
from .models import DemoPurge, GoLive
from .serializers import ClosedSerializer
from .views import _Holds


class GoLiveSerializer(ClosedSerializer):
    confirm = serializers.CharField(max_length=63)  # the client's slug, typed
    signed_off_on = serializers.DateField()
    signoff_note = serializers.CharField(max_length=500)
    # an Owner only: why the client goes live without a recent off-site backup
    override_reason = serializers.CharField(max_length=500, required=False, allow_blank=True)


class RecordSerializer(ClosedSerializer):
    confirm = serializers.CharField(max_length=63)  # the client's slug, typed
    went_live_on = serializers.DateField()
    signed_off_on = serializers.DateField()
    signoff_note = serializers.CharField(max_length=500)
    reason = serializers.CharField(max_length=500)
    demo_data_removed = serializers.BooleanField()  # the Owner's word: the panel cannot see it


class GoLiveView(APIView):
    def get_permissions(self):
        if self.request.method in SAFE_METHODS:
            return [IsAuthenticated(), _Holds(*CLIENT_READERS)]
        return [IsAuthenticated(), _Holds(golive.PERMISSION), _Holds(*CLIENT_READERS)]

    def _client(self, request, pk) -> Client:
        held = rbac.effective_permissions(request.user)
        key = next((key for key in CLIENT_READERS if key in held), CLIENT_READERS[0])
        client = Client.objects.for_user(request.user, key).filter(pk=pk).first()
        if client is None:
            raise NotFound
        return client

    def _answer(self, client: Client) -> Response:
        # guard: unscoped-ok: the go-live record of a client found through for_user
        record = GoLive.objects.filter(client=client).select_related("actor").first()
        data = None
        if record is not None:
            data = {
                "signed_off_on": record.signed_off_on,
                "signoff_note": record.signoff_note,
                "offsite_backup": record.offsite_backup,
                "override_reason": record.override_reason,
                "by_hand": record.by_hand,
                "actor": record.actor.email,
                "created_at": record.created_at,
            }
        # guard: unscoped-ok: the latest go-live attempt of a client found through for_user
        run = DemoPurge.objects.filter(client=client).order_by("-created_at").first()
        return Response(
            {
                "stage": client.stage,
                "went_live_at": client.went_live_at,
                "offsite_backup_waived": client.offsite_backup_waived,
                "checklist": [] if client.went_live_at else golive.checklist(client),
                "server_checks": [] if client.went_live_at else purge.checks_data(client, golive.servers_of(client)),
                "can_record_by_hand": golive.can_record_by_hand(client),
                "record": data,
                "demo_purge": purge.data(run),
                "demo_data_removed": purge.demo_data_removed(client),
            }
        )

    def get(self, request, pk):
        return self._answer(self._client(request, pk))

    def post(self, request, pk):
        serializer = GoLiveSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        client = self._client(request, pk)
        golive.go_live(
            request.user, client, confirm_slug=data["confirm"], signed_off_on=data["signed_off_on"],
            signoff_note=data["signoff_note"], override_reason=data.get("override_reason", ""),
            request=request._request,
        )  # fmt: skip
        response = self._answer(self._client(request, pk))
        response.status_code = 202
        return response


class GoLiveCheckView(GoLiveView):
    http_method_names = ["post", "options"]

    def post(self, request, pk):
        ClosedSerializer(data=request.data).is_valid(raise_exception=True)
        golive.check_servers(request.user, self._client(request, pk), request=request._request)
        response = self._answer(self._client(request, pk))
        response.status_code = 202
        return response


class GoLiveRecordView(GoLiveView):
    http_method_names = ["post", "options"]

    def post(self, request, pk):
        serializer = RecordSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        golive.record_by_hand(
            request.user, self._client(request, pk), confirm_slug=data["confirm"], went_live_on=data["went_live_on"],
            signed_off_on=data["signed_off_on"], signoff_note=data["signoff_note"], reason=data["reason"],
            demo_data_removed=data["demo_data_removed"], request=request._request,
        )  # fmt: skip
        return self._answer(self._client(request, pk))
