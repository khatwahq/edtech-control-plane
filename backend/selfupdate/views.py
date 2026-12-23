"""The panel self-update API: Owners only (design/panel-self-update.md). Every change is a POST (CSRF).

| Route | Method | What | Step-up |
| --- | --- | --- | --- |
| ``/api/panel-update/`` | GET | the switch, the latest check, the open update, the last ones | |
| ``/api/panel-update/previews/`` | POST ``{to}`` | ask the server what an update would do | |
| ``/api/panel-update/previews/<id>/`` | GET | the server's answer and its log | |
| ``/api/panel-update/requests/`` | POST ``{preview, alone_reason?}`` | ask for the update | panel.update_request |
| ``/api/panel-update/requests/<id>/`` | GET | one update, with its log | |
| ``/api/panel-update/requests/<id>/approve/`` | POST ``{to}`` | the second Owner | panel.update_approve |
| ``/api/panel-update/requests/<id>/cancel/`` | POST | until the server takes it | panel.update_cancel |
"""

from __future__ import annotations

from rest_framework import serializers, status
from rest_framework.exceptions import NotFound
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from rbac import services as rbac

from . import services
from .models import Preview, UpdateRequest

RECENT = 20


class ClosedSerializer(serializers.Serializer):
    def validate(self, attrs):
        unknown = sorted(set(getattr(self, "initial_data", {}) or {}) - set(self.fields))
        if unknown:
            raise serializers.ValidationError({key: ["Unknown field."] for key in unknown})
        return attrs


class PreviewSerializer(ClosedSerializer):
    to = serializers.CharField(max_length=40)


class RequestSerializer(ClosedSerializer):
    preview = serializers.UUIDField()
    alone_reason = serializers.CharField(max_length=500, required=False, allow_blank=True)


class ApproveSerializer(ClosedSerializer):
    to = serializers.CharField(max_length=40)


class EmptySerializer(ClosedSerializer):
    pass


def _valid(serializer_class, request) -> dict:
    serializer = serializer_class(data=request.data)
    serializer.is_valid(raise_exception=True)
    return dict(serializer.validated_data)


def _email(user) -> str | None:
    return user.email if user is not None else None


def _preview(row: Preview, *, log: bool = False) -> dict:
    data = {
        "id": str(row.pk),
        "to": row.to_commit,
        "from": row.from_commit,
        "state": row.state,
        "result": row.result,
        "detail": row.detail,
        "requested_by": _email(row.requested_by),
        "created_at": row.created_at,
        "finished_at": row.finished_at,
    }
    return data | {"log": row.log} if log else data


def _update(row: UpdateRequest, user, *, log: bool = False) -> dict:
    waiting = row.state == UpdateRequest.State.WAITING and not services.expired(row)
    data = {
        "id": str(row.pk),
        "preview": str(row.preview_id),
        "from": row.from_commit,
        "to": row.to_commit,
        "state": UpdateRequest.State.EXPIRED if services.expired(row) else row.state,
        "rule": row.rule,
        "alone_reason": row.alone_reason,
        "result": row.result,
        "requested_by": _email(row.requested_by),
        "approved_by": _email(row.approved_by),
        "cancelled_by": _email(row.cancelled_by),
        "created_at": row.created_at,
        "approved_at": row.approved_at,
        "dispatched_at": row.dispatched_at,
        "finished_at": row.finished_at,
        "can_approve": waiting and services.enabled() and row.requested_by_id != user.pk,
        "can_cancel": waiting or row.state == UpdateRequest.State.APPROVED,
    }
    return data | {"log": row.log, "detail": row.detail} if log else data


def _updates():
    # guard: unscoped-ok: Owners only (the views' permission)
    return UpdateRequest.objects.select_related("requested_by", "approved_by", "cancelled_by")


def _previews():
    # guard: unscoped-ok: Owners only (the views' permission)
    return Preview.objects.select_related("requested_by")


class _IsOwner(BasePermission):
    def has_permission(self, request, view):
        return rbac.is_owner(request.user)


class _OwnerView(APIView):
    permission_classes = [IsAuthenticated, _IsOwner]


class OverviewView(_OwnerView):
    def get(self, request):
        latest = _previews().first()
        rows = list(_updates()[:RECENT])
        return Response(
            {
                "enabled": services.enabled(),
                "another_owner": services.another_owner(request.user),
                "preview": _preview(latest) if latest else None,
                "updates": [_update(row, request.user) for row in rows],
            }
        )


class PreviewsView(_OwnerView):
    def post(self, request):
        data = _valid(PreviewSerializer, request)
        row = services.request_preview(request.user, to_commit=data["to"], request=request._request)
        return Response(_preview(row), status=status.HTTP_202_ACCEPTED)


class PreviewView(_OwnerView):
    def get(self, request, pk):
        row = _previews().filter(pk=pk).first()
        if row is None:
            raise NotFound
        return Response(_preview(row, log=True))


class RequestsView(_OwnerView):
    def post(self, request):
        data = _valid(RequestSerializer, request)
        row = services.request_update(
            request.user, preview_id=data["preview"], alone_reason=data.get("alone_reason", ""),
            request=request._request,
        )  # fmt: skip
        return Response(_update(row, request.user), status=status.HTTP_201_CREATED)


class RequestView(_OwnerView):
    def get(self, request, pk):
        row = _updates().filter(pk=pk).first()
        if row is None:
            raise NotFound
        return Response(_update(row, request.user, log=True))


class ApproveView(_OwnerView):
    def post(self, request, pk):
        data = _valid(ApproveSerializer, request)
        row = services.approve(request.user, pk, to_commit=data["to"], request=request._request)
        return Response(_update(row, request.user))


class CancelView(_OwnerView):
    def post(self, request, pk):
        _valid(EmptySerializer, request)
        row = services.cancel(request.user, pk, request=request._request)
        return Response(_update(row, request.user))
