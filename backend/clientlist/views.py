"""The clients list's API, read only. Both routes need a client reader (``clients.view`` or ``clients.manage``).

| Route | GET |
| --- | --- |
| ``/api/clients/summary/`` | ``/api/clients/`` (same filters, order and paging), each row with four more fields |
| ``/api/clients/counts/`` | the number of clients in each tab: ``all``, ``uat``, ``live``, ``stopped``, ``archived`` |

Both take one more filter, ``health``. Which permission shows each field: SECURITY_AND_PERMISSIONS.md §6.2zj.
"""

from __future__ import annotations

from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from fleet.models import CLIENT_READERS
from fleet.services import Pages
from rbac import services as rbac

from . import services


class _ReadsClients(BasePermission):
    def has_permission(self, request, view):
        held = rbac.effective_permissions(request.user)
        return any(key in held for key in CLIENT_READERS)


class _ListView(APIView):
    permission_classes = [IsAuthenticated, _ReadsClients]
    http_method_names = ["get", "head", "options"]


class ClientSummaryView(_ListView):
    def get(self, request):
        pages = Pages()
        rows = services.summary(
            request.user,
            request.query_params,
            lambda clients: pages.paginate_queryset(clients, request, view=self),
        )
        return pages.get_paginated_response(rows)


class ClientCountsView(_ListView):
    def get(self, request):
        return Response(services.counts(request.user, request.query_params))
