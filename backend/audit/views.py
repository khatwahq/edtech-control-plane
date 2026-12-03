"""Read-only audit API (SECURITY_AND_PERMISSIONS.md §7).

| Route | GET | POST | PUT | PATCH | DELETE |
| --- | --- | --- | --- | --- | --- |
| ``/api/audit/`` | audit.view (all: every event; own: the events the user did) | | | | |

Newest first, cursor-paginated. Filters: ``actor`` (staff user id), ``action`` (a catalog key), ``target_type`` and
``target_id``, ``outcome`` (``success``/``refused``), ``since`` and ``until`` (ISO 8601, inclusive). There is no write,
export or delete endpoint: nobody, an Owner included, changes the log through the application.
"""

from __future__ import annotations

import uuid

from django.utils.dateparse import parse_datetime
from rest_framework.exceptions import ValidationError
from rest_framework.pagination import CursorPagination
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.views import APIView

from rbac import services as rbac

from . import catalog
from .models import AuditEvent
from .serializers import AuditEventSerializer

PERMISSION = "audit.view"


class HoldsAuditView(BasePermission):
    """Narrows ``IsAuthenticated``: the user holds ``audit.view`` now, at any scope."""

    def has_permission(self, request, view):
        return PERMISSION in rbac.effective_permissions(request.user)


class NewestFirst(CursorPagination):
    ordering = "-seq"
    page_size = 50
    page_size_query_param = "page_size"
    max_page_size = 200


def _filters(params) -> dict:
    lookups: dict = {}
    if value := params.get("actor"):
        try:
            lookups["actor_id"] = uuid.UUID(value)
        except ValueError:
            raise ValidationError({"actor": ["Not a valid id."]}) from None
    if value := params.get("action"):
        try:
            lookups["action"] = catalog.get(value).key
        except KeyError:
            raise ValidationError({"action": ["Unknown action."]}) from None
    if value := params.get("outcome"):
        if value not in catalog.OUTCOMES:
            raise ValidationError({"outcome": [f"One of {', '.join(catalog.OUTCOMES)}."]})
        lookups["outcome"] = value
    for name in ("target_type", "target_id"):
        if value := params.get(name):
            lookups[name] = value[:64]
    for name, lookup in (("since", "created_at__gte"), ("until", "created_at__lte")):
        if value := params.get(name):
            moment = parse_datetime(value)
            if moment is None or moment.tzinfo is None:
                raise ValidationError({name: ["An ISO 8601 date and time with a time zone."]})
            lookups[lookup] = moment
    return lookups


class AuditEventListView(APIView):
    permission_classes = [IsAuthenticated, HoldsAuditView]

    def get(self, request):
        events = AuditEvent.objects.for_user(request.user, PERMISSION).filter(**_filters(request.query_params))
        paginator = NewestFirst()
        page = paginator.paginate_queryset(events, request, view=self)
        return paginator.get_paginated_response(AuditEventSerializer(page, many=True).data)
