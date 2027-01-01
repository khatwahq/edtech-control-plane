"""The contact details and payment numbers of a client's site (``deployments.site_settings``).

| Route | Method | |
| --- | --- | --- |
| ``/api/clients/<id>/site-settings/`` | GET | what the panel last read from each server (a client reader); payment
numbers only for a holder of ``clients.payment_edit`` |
| ``/api/clients/<id>/site-settings/refresh/`` | POST | reads every server again (202): ``clients.contact_edit`` or
``clients.payment_edit``, no step-up |
"""

from __future__ import annotations

from rest_framework.exceptions import NotFound
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from fleet.models import CLIENT_READERS, Client
from rbac import services as rbac

from . import site_settings
from .serializers import EmptySerializer
from .views import _Holds


class SiteSettingsView(APIView):
    http_method_names = ["get", "head", "options"]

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
