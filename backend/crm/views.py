"""crm API, prospects (docs/design/crm.md §2, §4, §7; PR C1). Default authentication and ``IsAuthenticated``,
narrowed by catalog permissions per method; every prospect comes from ``Prospect.objects.for_user`` under the
caller's widest CRM reader permission, so a prospect the caller may not see answers 404, exactly as one that does not
exist (§9.2). The services check the scope again under the locks (a visible prospect the caller may not manage: 403).

| Route | GET | POST | PATCH |
| --- | --- | --- | --- |
| ``/api/crm/options/`` | crm.view, crm.manage or crm.assign | | |
| ``/api/crm/prospects/`` | crm.view or crm.manage | crm.manage (create) | |
| ``/api/crm/prospects/<id>/`` | crm.view or crm.manage | | crm.manage |
| ``/api/crm/prospects/<id>/stage/``, ``lost/``, ``reopen/`` | | crm.manage | |
| ``/api/crm/prospects/<id>/assign/`` | | crm.assign | |
| ``/api/crm/prospects/assign/`` (bulk, at most 50) | | crm.assign | |
| ``/api/crm/prospects/lookup/`` (phone or email in the body) | | crm.view or crm.manage | |
| ``/api/crm/prospects/<id>/reveal/`` | | crm.manage | |

No answer but the reveal's carries a contact: lists none, the detail masked. The reveal, the lookup and a create or
edit that sets a contact (the duplicate check) share one per-user budget (``ContactThrottle``); a refused reveal or
duplicate check is recorded as refused. There is no DELETE: a prospect is lost, converted or erased.
"""

from __future__ import annotations

from django.db.models import Q
from rest_framework import status
from rest_framework.exceptions import NotFound, Throttled, ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import SAFE_METHODS, BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from core.querysets import ALL
from rbac import services as rbac

from . import serializers as s
from . import services
from .exceptions import StaleVersion
from .models import CONTACT_FIELDS, LOST, PROSPECT_READERS, WON, LostReason, Prospect, Source, Stage
from .throttles import ContactThrottle

SEARCH_MAX = 100


class Pages(PageNumberPagination):
    page_size = 50
    page_size_query_param = "page_size"
    max_page_size = 50  # §7: at most 50 rows per page


class HoldsAny(BasePermission):
    """Narrows ``IsAuthenticated``: the user holds one of ``keys`` now, at any scope (the service decides again under
    the actor's row lock)."""

    def __init__(self, *keys: str):
        self.keys = keys

    def has_permission(self, request, view):
        held = rbac.effective_permissions(request.user)
        return any(key in held for key in self.keys)


def _valid(serializer_class, request, *, partial: bool = False) -> dict:
    serializer = serializer_class(data=request.data, partial=partial)
    serializer.is_valid(raise_exception=True)
    return dict(serializer.validated_data)


def reader_key(user) -> str:
    """The CRM reader permission with the widest scope the user holds (``crm.view`` or ``crm.manage``): a prospect is
    visible to whoever may view or manage it."""
    held = rbac.effective_permissions(user)
    return max(PROSPECT_READERS, key=lambda key: {ALL: 2}.get(held.get(key), 1 if key in held else 0))


def visible(user):
    return Prospect.objects.for_user(user, reader_key(user)).select_related("assignee")


def _throttle(request, view) -> None:
    """One request against the contact budget: raises ``Throttled`` (429) when it is spent."""
    throttle = ContactThrottle()
    if not throttle.allow_request(request, view):
        raise Throttled(wait=throttle.wait())


def _no_store(response: Response) -> Response:
    response["Cache-Control"] = "no-store"
    return response


class _ProspectView(APIView):
    read_permissions: tuple[str, ...] = PROSPECT_READERS
    write_permission = "crm.manage"

    def get_permissions(self):
        if self.request.method in SAFE_METHODS:
            return [IsAuthenticated(), HoldsAny(*self.read_permissions)]
        return [IsAuthenticated(), HoldsAny(self.write_permission)]

    def _prospect(self, request, pk) -> Prospect:
        prospect = visible(request.user).filter(pk=pk).first()
        if prospect is None:
            raise NotFound
        return prospect

    def _detail(self, request, pk) -> dict:
        return s.ProspectDetailSerializer(self._prospect(request, pk)).data

    def _write(self, request, pk, call):
        prospect = self._prospect(request, pk)
        try:
            call(prospect)
        except StaleVersion as exc:  # the actor passed every check: show them the prospect as it is now
            current = self._detail(request, pk)
            exc.extra = {"version": current["version"], "current": current}
            raise
        try:
            return _no_store(Response(self._detail(request, pk)))
        except NotFound:  # e.g. reassigned away from an 'own' actor: done, and no longer theirs to see
            return Response(status=status.HTTP_204_NO_CONTENT)


def _sets_contact(data: dict) -> bool:
    return any(data.get(field) for field in CONTACT_FIELDS)


class ProspectListView(_ProspectView):
    def get(self, request):
        params = request.query_params
        prospects = visible(request.user)
        if stage := params.get("stage"):
            prospects = prospects.filter(stage_id=stage)
        elif params.get("include_closed") != "true":
            prospects = prospects.exclude(stage_id__in=[WON, LOST])  # §6: lost and converted have their own pills
        if source := params.get("source"):
            prospects = prospects.filter(source_id=source)
        if assignee := params.get("assignee"):
            prospects = self._by_assignee(request, prospects, assignee)
        if search := params.get("search", "").strip()[:SEARCH_MAX]:
            prospects = prospects.filter(Q(name__icontains=search) | Q(brand_name__icontains=search))
        sort = params.get("sort", "-created_at")
        if sort not in ("created_at", "-created_at", "name", "-name"):
            raise ValidationError({"sort": ["One of created_at, -created_at, name, -name."]})
        prospects = prospects.order_by(sort, "id")
        paginator = Pages()
        page = paginator.paginate_queryset(prospects, request, view=self)
        return paginator.get_paginated_response(s.ProspectSerializer(page, many=True).data)

    @staticmethod
    def _by_assignee(request, prospects, assignee: str):
        if assignee == "me":
            return prospects.filter(assignee=request.user)
        # 'unassigned' and a person: only at scope 'all' (§9.2); under 'own' every visible prospect is the caller's
        if rbac.effective_permissions(request.user).get(reader_key(request.user)) != ALL:
            raise ValidationError({"assignee": ["Only 'me' at your scope."]})
        if assignee == "unassigned":
            return prospects.filter(assignee__isnull=True)
        try:
            return prospects.filter(assignee_id=s.serializers.UUIDField().to_internal_value(assignee))
        except s.serializers.ValidationError:
            raise ValidationError({"assignee": ["'me', 'unassigned' or a staff user's id."]}) from None

    def post(self, request):
        data = _valid(s.ProspectCreateSerializer, request)
        kwargs = {"assignee_id": data.pop("assignee")} if "assignee" in data else {}
        if _sets_contact(data):
            try:
                _throttle(request, self)
            except Throttled:
                services.record_throttled("crm.prospect_created", request._request, request.user)
                raise
        prospect = services.create_prospect(request.user, data=data, request=request._request, **kwargs)
        # guard: unscoped-ok: the row this request just created (the creator may have assigned it away)
        created = Prospect.objects.select_related("assignee").get(pk=prospect.pk)
        return Response(s.ProspectSerializer(created).data, status=status.HTTP_201_CREATED)


class ProspectDetailView(_ProspectView):
    def get(self, request, pk):
        return _no_store(Response(self._detail(request, pk)))

    def patch(self, request, pk):
        data = _valid(s.ProspectUpdateSerializer, request, partial=True)
        version = data.pop("version", None)
        if _sets_contact(data):
            prospect = self._prospect(request, pk)
            try:
                _throttle(request, self)
            except Throttled:
                services.record_throttled("crm.prospect_updated", request._request, request.user, prospect.pk)
                raise
        return self._write(
            request,
            pk,
            lambda prospect: services.update_prospect(
                request.user, prospect, changes=data, version=version, request=request._request
            ),
        )


class ProspectStageView(_ProspectView):
    def post(self, request, pk):
        data = _valid(s.StageChangeSerializer, request)
        return self._write(
            request,
            pk,
            lambda prospect: services.change_stage(
                request.user, prospect, stage=data["stage"], version=data.get("version"), request=request._request
            ),
        )


class ProspectLostView(_ProspectView):
    def post(self, request, pk):
        data = _valid(s.LostSerializer, request)
        return self._write(
            request,
            pk,
            lambda prospect: services.mark_lost(
                request.user,
                prospect,
                reason=data["reason"],
                description=data.get("description", ""),
                version=data.get("version"),
                request=request._request,
            ),
        )


class ProspectReopenView(_ProspectView):
    def post(self, request, pk):
        version = _valid(s.VersionSerializer, request).get("version")
        return self._write(
            request,
            pk,
            lambda prospect: services.reopen(request.user, prospect, version=version, request=request._request),
        )


class ProspectAssignView(_ProspectView):
    write_permission = "crm.assign"

    def post(self, request, pk):
        data = _valid(s.AssignSerializer, request)
        return self._write(
            request,
            pk,
            lambda prospect: services.assign(
                request.user,
                [(prospect.pk, data.get("version"))],
                assignee_id=data["assignee"],
                request=request._request,
            ),
        )


class ProspectBulkAssignView(_ProspectView):
    """Assigns up to 50 explicitly listed prospects to one person (or unassigns them): all or nothing. Any prospect the
    caller may not see answers 404 for the whole request, without saying which."""

    write_permission = "crm.assign"

    def post(self, request):
        data = _valid(s.BulkAssignSerializer, request)
        items = [(item["id"], item.get("version")) for item in data["items"]]
        wanted = {pk for pk, _ in items}
        if visible(request.user).filter(pk__in=wanted).count() != len(wanted):
            raise NotFound
        rows = services.assign(request.user, items, assignee_id=data["assignee"], bulk=True, request=request._request)
        return Response({"assigned": len(rows)})


class ProspectLookupView(_ProspectView):
    """Exact match on a phone number (in phone or WhatsApp) or an email address, among the prospects the caller may
    see. The value travels in the body; the answer is the list form (no contact data). Throttled with the reveal."""

    write_permission = ""

    def get_permissions(self):
        return [IsAuthenticated(), HoldsAny(*self.read_permissions)]

    def post(self, request):
        data = _valid(s.LookupSerializer, request)
        _throttle(request, self)
        field, value = ("email", data["email"]) if data.get("email") else ("phone", data["phone"])
        found = services.find_by_contact(field, value).values_list("pk", flat=True)
        rows = visible(request.user).filter(pk__in=list(found)).order_by("-created_at", "id")[: Pages.page_size]
        return _no_store(Response({"results": s.ProspectSerializer(rows, many=True).data}))


class ProspectRevealView(_ProspectView):
    """One contact in clear (``{field, value}``), for ``crm.manage`` covering the prospect: audited, throttled, never
    cached."""

    def post(self, request, pk):
        data = _valid(s.RevealSerializer, request)
        prospect = self._prospect(request, pk)
        try:
            _throttle(request, self)
        except Throttled:
            services.record_throttled(
                "crm.contact_revealed", request._request, request.user, prospect.pk, {"field": data["field"]}
            )
            raise
        value = services.reveal(request.user, prospect, field=data["field"], request=request._request)
        return _no_store(Response({"field": data["field"], "value": value}))


class OptionsView(APIView):
    """The pipeline's reference data for pickers and pills: stages, lost reasons and sources (inactive ones included,
    flagged, so a prospect still on one shows its name). Editing them is PR C7."""

    def get_permissions(self):
        return [IsAuthenticated(), HoldsAny(*PROSPECT_READERS, "crm.assign")]

    def get(self, request):
        return Response(
            {
                # guard: unscoped-ok: reference data (the pipeline's stages), the same for every CRM reader
                "stages": s.StageSerializer(Stage.objects.all(), many=True).data,
                # guard: unscoped-ok: reference data (lost reasons), the same for every CRM reader
                "lost_reasons": s.LostReasonSerializer(LostReason.objects.all(), many=True).data,
                # guard: unscoped-ok: reference data (sources), the same for every CRM reader
                "sources": s.SourceSerializer(Source.objects.all(), many=True).data,
            }
        )
