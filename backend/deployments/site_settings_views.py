"""The contact details and payment numbers of a client's site (``deployments.site_settings``).

| Route | Method | |
| --- | --- | --- |
| ``/api/clients/<id>/site-settings/`` | GET | what the panel last read from each server (a client reader); payment
numbers only for a holder of ``clients.payment_edit`` |
| | POST | changes them (202; ``deployments.site_changes``): each block its own permission, step-up
``clients.site_settings`` |
| ``/api/clients/<id>/site-settings/refresh/`` | POST | reads every server again (202): ``clients.contact_edit`` or
``clients.payment_edit``, no step-up |
"""

from __future__ import annotations

from rest_framework import serializers
from rest_framework.exceptions import NotFound
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from fleet.models import CLIENT_READERS, Client
from rbac import services as rbac

from . import site_changes, site_settings
from .serializers import ClosedSerializer, EmptySerializer
from .views import _Holds


class ChangeSerializer(ClosedSerializer):
    version = serializers.IntegerField(min_value=0)
    servers = serializers.ListField(child=serializers.UUIDField(), min_length=1, max_length=20)
    # the changed keys only; ``site_changes`` checks names and values, and names the field that is wrong
    contact = serializers.DictField(required=False, default=dict)
    payment = serializers.DictField(required=False, default=dict)
    confirm_payment = serializers.DictField(required=False, default=dict)  # InstaPay and wallet typed again
    accept_open_exams = serializers.BooleanField(required=False, default=False)


class SiteSettingsView(APIView):
    http_method_names = ["get", "head", "post", "options"]

    def get_permissions(self):
        return [IsAuthenticated(), _Holds(*CLIENT_READERS)]

    def _client(self, request, pk) -> Client:
        held = rbac.effective_permissions(request.user)
        key = next((key for key in CLIENT_READERS if key in held), CLIENT_READERS[0])
        client = Client.objects.for_user(request.user, key).filter(pk=pk).first()
        if client is None:
            raise NotFound
        return client

    def get(self, request, pk):
        return Response(site_settings.view(request.user, self._client(request, pk)))

    def post(self, request, pk):
        serializer = ChangeSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        client = self._client(request, pk)
        site_changes.request_change(request.user, client, request=request._request, **serializer.validated_data)
        return Response(site_settings.view(request.user, client), status=202)


class SiteSettingsRefreshView(SiteSettingsView):
    http_method_names = ["post", "options"]

    def get_permissions(self):
        edit = _Holds(site_settings.CONTACT_EDIT, site_settings.PAYMENT_EDIT)
        return [*super().get_permissions(), edit]

    def post(self, request, pk):
        EmptySerializer(data=request.data).is_valid(raise_exception=True)
        client = self._client(request, pk)
        site_settings.request_refresh(request.user, client, request=request._request)
        return Response(site_settings.view(request.user, client), status=202)
