from django.http import HttpResponse, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from rest_framework import serializers
from rest_framework.exceptions import NotFound
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from fleet.models import Client
from rbac import services as rbac

from . import receiver, services
from .models import VIEW


@csrf_exempt  # no session, no cookie: the agent's report token is the only credential (edtech-learning/1)
@require_POST
def document_report(request):
    answer = receiver.receive(request)
    if answer.status in (204, 401):
        return HttpResponse(status=answer.status)
    data = {"code": answer.code}
    if answer.highest_revision is not None:
        data["highest_revision"] = answer.highest_revision
    return JsonResponse(data, status=answer.status)


class HoldsAll(BasePermission):
    def __init__(self, *keys: str):
        self.keys = set(keys)

    def has_permission(self, request, view):
        return self.keys <= set(rbac.effective_permissions(request.user))


class _Strict(serializers.Serializer):
    def to_internal_value(self, data):
        if isinstance(data, dict) and set(data) - set(self.fields):
            raise serializers.ValidationError({name: ["Unknown field."] for name in set(data) - set(self.fields)})
        return super().to_internal_value(data)


class SwitchSerializer(_Strict):
    enabled = serializers.BooleanField()
    version = serializers.IntegerField(min_value=0)


class ClientLearningView(APIView):
    """Whether a client's learning reports are collected, and which days have arrived. No figure of a report."""

    def get_permissions(self):
        keys = (VIEW,) if self.request.method in ("GET", "HEAD", "OPTIONS") else (VIEW, services.MANAGE)
        return [IsAuthenticated(), HoldsAll(*keys)]

    def _client(self, request, pk) -> Client:
        client = Client.business.for_user(request.user, VIEW).filter(pk=pk).first()
        if client is None:
            raise NotFound
        return client

    def get(self, request, pk):
        return Response(services.status(request.user, self._client(request, pk)))

    def put(self, request, pk):
        client = self._client(request, pk)
        serializer = SwitchSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        services.set_enabled(request.user, client, **serializer.validated_data, request=request._request)
        return Response(services.status(request.user, client))
