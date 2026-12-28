"""Read-only audit API (SECURITY_AND_PERMISSIONS.md §7).

| Route | GET | POST | PUT | PATCH | DELETE |
| --- | --- | --- | --- | --- | --- |
| ``/api/audit/`` | audit.view (all: every event; own: the events the user did) | | | | |
| ``/api/audit/actions/`` | audit.view: every action of the catalog, for the action filter | | | | |

Newest first, cursor-paginated. Filters: ``actor`` (staff user id), ``action`` (a catalog key), ``target_type`` and
``target_id``, ``outcome`` (``success``/``refused``), ``since`` and ``until`` (ISO 8601, inclusive), and ``search``: a
part of the action's key or label, of the actor's label or name, of the target's id, or of an invoice number or release
tag in the details, in any case. A target's name is searched only among the names the answer shows this reader
(``targets.named_like``), so a search never confirms a name they may not see. ``area`` is one part of the panel
(``catalog.AREAS``, or ``other``). ``search_action`` (catalog keys, comma-separated) widens ``search``
with the actions whose words in the reader's language match it: the panel holds those words. There is no write, export
or delete endpoint: nobody, an Owner included, changes the log through the application.

``actor_name`` and ``target_name`` are looked up when the log is read and never stored (``audit.targets``: a target's
name only for a reader who may see that object).
"""

from __future__ import annotations

import uuid

from django.db.models import F, Q
from django.utils.dateparse import parse_datetime
from rest_framework.exceptions import ValidationError
from rest_framework.pagination import CursorPagination
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from rbac import services as rbac

from . import catalog, targets
from .models import AuditEvent
from .serializers import AuditEventSerializer

PERMISSION = "audit.view"
SEARCH_MAX = 100
SEARCH_ACTIONS_MAX = 100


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
    if value := params.get("area"):
        if value not in (*catalog.AREAS, catalog.OTHER):
            raise ValidationError({"area": ["Unknown area."]})
        lookups["action__in"] = [action.key for action in catalog.actions() if catalog.area_of(action.key) == value]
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


def _search(user, params) -> Q:
    text = params.get("search", "").strip()
    if not text:
        return Q()
    if len(text) > SEARCH_MAX or "\x00" in text:
        raise ValidationError({"search": [f"At most {SEARCH_MAX} characters of plain text."]})
    known = {action.key for action in catalog.actions()}
    named = {key for key in params.get("search_action", "").split(",") if key}
    if len(named) > SEARCH_ACTIONS_MAX or not named <= known:
        raise ValidationError({"search_action": [f"At most {SEARCH_ACTIONS_MAX} known actions."]})
    labelled = {action.key for action in catalog.actions() if text.casefold() in action.label.casefold()} | named
    return (
        Q(action__in=labelled)
        | Q(action__icontains=text)
        | Q(actor_label__icontains=text)
        | Q(actor__name__icontains=text)
        | Q(target_id__icontains=text)
        | Q(details__number__icontains=text)
        | Q(details__tag__icontains=text)
        | targets.named_like(user, text)
    )


class AuditEventListView(APIView):
    permission_classes = [IsAuthenticated, HoldsAuditView]

    def get(self, request):
        params = request.query_params
        found = _search(request.user, params)
        events = AuditEvent.objects.for_user(request.user, PERMISSION).filter(found, **_filters(params))
        paginator = NewestFirst()
        page = paginator.paginate_queryset(events.annotate(actor_name=F("actor__name")), request, view=self)
        context = {"target_names": targets.names(request.user, page)}
        return paginator.get_paginated_response(AuditEventSerializer(page, many=True, context=context).data)


class AuditActionListView(APIView):
    """The fixed catalog, not what the log holds: a reader of their own events learns nothing about the others'."""

    permission_classes = [IsAuthenticated, HoldsAuditView]

    def get(self, request):
        rows = [{"key": a.key, "label": a.label, "legacy": a.legacy} for a in catalog.actions()]
        return Response({"results": rows})
