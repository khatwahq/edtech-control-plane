"""``GET /api/onboarding/panel-checks/``: the wizard's panel-wide checks (``panel_checks``). ``clients.onboard``."""

from __future__ import annotations

from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from core.querysets import ALL
from rbac import services as rbac

from . import panel_checks


class _HoldsOnboard(BasePermission):
    def has_permission(self, request, view):
        return rbac.effective_permissions(request.user).get("clients.onboard") == ALL


class PanelChecksView(APIView):
    def get_permissions(self):
        return [IsAuthenticated(), _HoldsOnboard()]

    def get(self, request):
        response = Response({"results": panel_checks.results()})
        response["Cache-Control"] = "no-store"
        return response
