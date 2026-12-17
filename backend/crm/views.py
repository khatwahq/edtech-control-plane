"""crm API, prospects (docs/design/crm.md §2, §4, §7; PR C1). Default authentication and ``IsAuthenticated``,
narrowed by catalog permissions per method; every prospect comes from ``Prospect.objects.for_user`` under the
caller's widest CRM reader permission, so a prospect the caller may not see answers 404, exactly as one that does not
exist (§9.2). The services check the scope again under the locks (a visible prospect the caller may not manage: 403).

| Route | GET | POST | PATCH |
| --- | --- | --- | --- |
| ``/api/crm/options/`` | crm.view, crm.manage, crm.assign or pipeline.configure | | |
| ``/api/crm/pipeline/<list>/`` (PR C7: ``stages``, ``lost-reasons``, ``sources``) | | pipeline.configure (add) | |
| ``/api/crm/pipeline/<list>/<id>/`` (PR C7) | | | pipeline.configure |
| ``/api/crm/pipeline/<list>/order/`` (PR C7, the full new order) | | pipeline.configure | |
| ``/api/crm/prospects/`` | crm.view or crm.manage | crm.manage (create) | |
| ``/api/crm/prospects/counts/`` (C3, the pills; ``board=true``: C4, the board) | crm.view or crm.manage | | |
| ``/api/crm/assignees/`` (PR C3, the picker) | crm.assign, or a reader at scope all | | |
| ``/api/crm/prospects/<id>/`` | crm.view or crm.manage | | crm.manage |
| ``/api/crm/prospects/<id>/stage/``, ``lost/``, ``reopen/`` | | crm.manage | |
| ``/api/crm/prospects/<id>/assign/`` | | crm.assign | |
| ``/api/crm/prospects/assign/`` (bulk, at most 50) | | crm.assign | |
| ``/api/crm/prospects/lookup/`` (phone or email in the body) | | crm.view or crm.manage | |
| ``/api/crm/prospects/<id>/reveal/`` | | crm.manage | |
| ``/api/crm/prospects/<id>/timeline/`` (PR C2) | crm.view or crm.manage | | |
| ``/api/crm/prospects/<id>/activities/``, ``notes/`` (PR C2) | | crm.manage | |
| ``/api/crm/prospects/<id>/follow-ups/`` (PR C2) | crm.view or crm.manage | crm.manage | |
| ``/api/crm/follow-ups/`` ("My follow-ups", PR C2) | crm.view or crm.manage | | |
| ``/api/crm/follow-ups/<id>/complete/``, ``reschedule/``, ``cancel/`` (PR C2) | | crm.manage | |
| ``/api/crm/follow-ups/counts/`` (PR C5, the pills and the 7-day strip) | crm.view or crm.manage | | |
| ``/api/crm/follow-ups/reminders/`` (PR C5, the sidebar badge and the toasts) | crm.view or crm.manage | | |
| ``/api/crm/follow-ups/<id>/reminded/`` (PR C5, mine only) | | crm.view or crm.manage | |
| ``/api/crm/activities/`` (PR C-B; deleted leads: ``crm.view_deleted``) | crm.view or crm.manage | | |
| ``/api/crm/preferences/`` (PR C-B, my own sound switch) | crm.view or crm.manage | | crm.view or crm.manage (PUT) |
| ``/api/crm/prospects/<id>/convert/`` (PR C6) | | crm.manage and clients.manage | |
| ``/api/crm/prospects/by-client/<client id>/`` (PR C6, "Sales history") | crm.view or crm.manage | | |

Activities and follow-ups follow their prospect: found through ``for_user`` under the same reader permission, so one
of a prospect the caller may not see answers 404. No answer about them carries a contact.

No answer but the reveal's carries a contact: lists none, the detail masked. The reveal, the lookup and a create or
edit that sets a contact (the duplicate check) share one per-user budget (``ContactThrottle``); a refused reveal or
duplicate check is recorded as refused. There is no DELETE: a prospect is lost, converted or erased.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

from django.db.models import Count, Exists, F, OuterRef, Q, Subquery
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import NotFound, PermissionDenied, Throttled, ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import SAFE_METHODS, BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import StaffUser
from core.querysets import ALL, SELF
from fleet.models import CLIENT_READERS
from rbac import services as rbac

from . import duplicates, lists, pipeline, rotation, services
from . import serializers as s
from .exceptions import StaleVersion
from .models import (
    CONTACT_FIELDS,
    DONE,
    DONE_TAB,
    DUE,
    LOST,
    OPEN_STATUSES,
    OVERDUE,
    PEOPLE_KINDS,
    PROSPECT_READERS,
    TABS,
    UPCOMING,
    WON,
    ActivityKind,
    CrmPreference,
    DuplicateCase,
    FollowUp,
    Kind,
    LostReason,
    Prospect,
    ProspectActivity,
    Source,
    Stage,
    status_filter,
    strip_days,
    tab_filter,
)
from .throttles import ContactThrottle

SEARCH_MAX = 100
# the list's sorts (§7); a prospect with no activity yet sorts last either way
SORTS = {
    "created_at": (F("created_at").asc(),),
    "-created_at": (F("created_at").desc(),),
    "name": (F("name").asc(),),
    "-name": (F("name").desc(),),
    "last_activity_at": (F("last_activity_at").asc(nulls_last=True),),
    "-last_activity_at": (F("last_activity_at").desc(nulls_last=True),),
    "archived_at": (F("archived_at").asc(nulls_last=True),),
    "-archived_at": (F("archived_at").desc(nulls_last=True),),
    "deleted_at": (F("deleted_at").asc(nulls_last=True),),
    "-deleted_at": (F("deleted_at").desc(nulls_last=True),),
    # the next open follow-up's due date and time (``with_next_followup``); a prospect with none sorts last
    "next_follow_up": (F("next_due_on").asc(nulls_last=True), F("next_due_time").asc(nulls_first=True)),
    "-next_follow_up": (F("next_due_on").desc(nulls_last=True), F("next_due_time").desc(nulls_last=True)),
}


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
    """The leads the caller's CRM reader permission reaches, DELETED ones left out (they are seen only with
    ``crm.view_deleted``, in the Deleted list: ``deleted_leads``). Archived and duplicate leads are in it
    (read-only)."""
    return (
        Prospect.objects.for_user(user, reader_key(user))
        .filter(deleted_at__isnull=True)
        .select_related("assignee", "created_by", "converted_client", "archived_by", "deleted_by")
    )


def deleted_leads(user):
    """The Deleted list: ``crm.view_deleted``, at its own scope."""
    return (
        Prospect.objects.for_user(user, "crm.view_deleted")
        .filter(deleted_at__isnull=False)
        .select_related("assignee", "created_by", "converted_client", "archived_by", "deleted_by")
    )


def rotated_leads(user):
    """The Rotated list: ``crm.view_rotated``, at its own scope; open leads in the work lists the rotation moved."""
    return (
        Prospect.objects.for_user(user, "crm.view_rotated")
        .live()
        .filter(is_rotated=True)
        .select_related("assignee", "created_by", "converted_client", "archived_by", "deleted_by")
    )


def sees_clients(user) -> bool:
    """Whether the user may see clients (``clients.view`` or ``clients.manage``; clients have no 'own' scope): only
    then does a converted prospect name and link its client (PR C6)."""
    held = rbac.effective_permissions(user)
    return any(key in held for key in CLIENT_READERS)


def detail(request, prospect: Prospect) -> dict:
    return s.ProspectDetailSerializer(prospect, context={"sees_clients": sees_clients(request.user)}).data


class HoldsAll(BasePermission):
    """Narrows ``IsAuthenticated``: the user holds every one of ``keys`` now, at any scope (the service decides the
    scope again under the actor's row lock)."""

    def __init__(self, *keys: str):
        self.keys = keys

    def has_permission(self, request, view):
        held = rbac.effective_permissions(request.user)
        return all(key in held for key in self.keys)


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
        if prospect is None and request.method in SAFE_METHODS:  # a deleted lead is readable with crm.view_deleted
            prospect = deleted_leads(request.user).filter(pk=pk).first()
        if prospect is None:
            raise NotFound
        return prospect

    def _detail(self, request, pk) -> dict:
        return detail(request, self._prospect(request, pk))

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


NEXT_STATUSES = ("none", UPCOMING, DUE, OVERDUE)
DATE_FILTERS = {  # a Cairo date, inclusive on both ends (§7: created between, last activity between)
    "created_from": "created_at__date__gte",
    "created_to": "created_at__date__lte",
    "activity_from": "last_activity_at__date__gte",
    "activity_to": "last_activity_at__date__lte",
}


def _open_followups():
    # guard: unscoped-ok: a correlated subquery over the follow-ups of prospects already narrowed by for_user
    return FollowUp.objects.filter(prospect=OuterRef("pk")).open()


def with_next_followup(prospects):
    """Each prospect's next open follow-up (the earliest due: by date, an untimed one first), as ``next_due_on`` and
    ``next_due_time``, for the list's column and its sort."""
    earliest = _open_followups().order_by("due_on", F("due_time").asc(nulls_first=True), "created_at", "id")
    return prospects.annotate(
        next_due_on=Subquery(earliest.values("due_on")[:1]),
        next_due_time=Subquery(earliest.values("due_time")[:1]),
    )


def _next_status(prospects, wanted: str, now):
    """§7's "next follow-up status": ``none`` (no open follow-up: "No next step"), ``overdue`` (one is overdue),
    ``due`` (one is due, none overdue) or ``upcoming`` (every open one is still upcoming)."""
    if wanted not in NEXT_STATUSES:
        raise ValidationError({"next": [f"One of {', '.join(NEXT_STATUSES)}."]})
    has = {status: Exists(_open_followups().filter(status_filter(status, now))) for status in (DUE, OVERDUE)}
    if wanted == "none":
        return prospects.filter(~Exists(_open_followups()))
    if wanted == OVERDUE:
        return prospects.filter(has[OVERDUE])
    if wanted == DUE:
        return prospects.filter(has[DUE] & ~has[OVERDUE])
    return prospects.filter(Exists(_open_followups()) & ~has[DUE] & ~has[OVERDUE])


def _date(name: str, value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValidationError({name: ["A date, YYYY-MM-DD."]}) from None


LISTS = ("all", "fresh", "cold", "mine", "rotated", "archived", "deleted")  # "duplicate" is the cases' own page


def list_base(user, which: str):
    """The leads of one sub-list (PR C-A, §12), as the Deal CRM defines them, adapted: All, Fresh, Cold and Mine are the
    work lists (not archived, deleted or in a duplicate case); Rotated needs ``crm.view_rotated``, Deleted
    ``crm.view_deleted``; Archived is every lead the caller's reader permission reaches that is archived."""
    if which not in LISTS:
        raise ValidationError({"list": [f"One of {', '.join(LISTS)}."]})
    if which == "rotated":
        if "crm.view_rotated" not in rbac.effective_permissions(user):
            raise PermissionDenied
        return rotated_leads(user)
    if which == "deleted":
        if "crm.view_deleted" not in rbac.effective_permissions(user):
            raise PermissionDenied
        return deleted_leads(user)
    if which == "archived":
        return visible(user).filter(archived_at__isnull=False)
    base = visible(user).live()
    return base.filter(assignee=user) if which == "mine" else base


class ProspectListView(_ProspectView):
    @classmethod
    def narrow(cls, request, prospects):
        """The search and the drawer's filters that are not the pills' own (§7): source, assignee, subject, lost
        reason, created between, last activity between. Every one runs on the caller's scoped queryset."""
        params = request.query_params
        if source := params.get("source"):
            prospects = prospects.filter(source_id=source)
        if assignee := params.get("assignee"):
            prospects = cls._by_assignee(request, prospects, assignee)
        if search := params.get("search", "").strip()[:SEARCH_MAX]:
            prospects = prospects.filter(Q(name__icontains=search) | Q(brand_name__icontains=search))
        if subject := params.get("subject", "").strip()[:SEARCH_MAX]:
            prospects = prospects.filter(subject__icontains=subject)
        if reason := params.get("lost_reason"):
            prospects = prospects.filter(lost_reason_id=reason)
        for name, lookup in DATE_FILTERS.items():
            if value := params.get(name):
                prospects = prospects.filter(**{lookup: _date(name, value)})
        return prospects

    def get(self, request):
        params = request.query_params
        which = params.get("list", "all")
        prospects = self.narrow(request, list_base(request.user, which))
        if which in ("fresh", "cold"):
            prospects = prospects.filter(kind=which)
        if stage := params.get("stage"):
            prospects = prospects.filter(stage_id=stage)
        elif which in ("archived", "deleted"):
            pass  # these lists show every stage
        elif params.get("include_closed") != "true" and not params.get("lost_reason"):
            prospects = prospects.exclude(stage_id__in=[WON, LOST])  # §6: lost and converted have their own pills
        now = timezone.now()
        if wanted := params.get("next"):
            prospects = _next_status(prospects, wanted, now)
        sort = params.get("sort") or ("-deleted_at" if which == "deleted" else "-created_at")
        if sort not in SORTS:
            raise ValidationError({"sort": [f"One of {', '.join(SORTS)}."]})
        prospects = with_next_followup(prospects).order_by(*SORTS[sort], "id")
        paginator = Pages()
        page = paginator.paginate_queryset(prospects, request, view=self)
        rows = s.ProspectSerializer(page, many=True, context={"now": now}).data
        return paginator.get_paginated_response(rows)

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


class ProspectCountsView(_ProspectView):
    """The list's pill counts in one answer (§6, §7), on the caller's scoped queryset (§9.2), never on all prospects.
    The search and the drawer's filters apply (``ProspectListView.narrow``); the pills' own filters (stage, next
    follow-up status, closed stages) do not, since each pill sets them. ``stages``: every stage's slug with its count;
    ``open``: "All open"; ``mine``: open and assigned to the caller; ``no_next_step``: open with no open follow-up.

    ``board=true`` (PR C4, the board's column headers): the board has no pills, its columns are the stages, so the
    drawer's next follow-up status applies to the counts too, as it does to each column's cards."""

    def get(self, request):
        rows = ProspectListView.narrow(request, visible(request.user).live()).order_by()
        if request.query_params.get("board") == "true" and (wanted := request.query_params.get("next")):
            rows = _next_status(rows, wanted, timezone.now())
        by_stage = dict(rows.values_list("stage_id").annotate(n=Count("id")).values_list("stage_id", "n"))
        # guard: unscoped-ok: reference data (the pipeline's stages), the same for every CRM reader
        stages = {slug: by_stage.get(slug, 0) for slug in Stage.objects.values_list("slug", flat=True)}
        open_rows = rows.exclude(stage_id__in=[WON, LOST])
        totals = open_rows.aggregate(
            open=Count("id"),
            mine=Count("id", filter=Q(assignee=request.user)),
            no_next_step=Count("id", filter=~Exists(_open_followups())),
        )
        return _no_store(Response({"stages": stages, **totals}))


class AssigneesView(APIView):
    """The people a prospect can be assigned to (they hold ``crm.view`` now: check 2 of §4.1), for the Assign dialog
    and the drawer's person filter: id and name only. For ``crm.assign`` holders and readers at scope ``all`` (who may
    filter by a person, §7); the service checks every assignment again."""

    def get_permissions(self):
        return [IsAuthenticated(), HoldsAny(*PROSPECT_READERS, "crm.assign")]

    def get(self, request):
        held = rbac.effective_permissions(request.user)
        if held.get("crm.assign") != ALL and held.get(reader_key(request.user)) != ALL:
            raise PermissionDenied
        # guard: unscoped-ok: staff names for a picker, to crm.assign holders and readers at scope all only
        people = StaffUser.objects.filter(is_active=True).order_by("name", "id")
        rows = [person for person in people if "crm.view" in rbac.effective_permissions(person)]
        return _no_store(Response({"results": s.AssigneeSerializer(rows, many=True).data}))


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
        rows = with_next_followup(visible(request.user).filter(pk__in=list(found)))
        rows = rows.order_by("-created_at", "id")[: Pages.page_size]
        context = {"now": timezone.now()}
        return _no_store(Response({"results": s.ProspectSerializer(rows, many=True, context=context).data}))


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


class ProspectConvertView(_ProspectView):
    """Converts an open prospect into a new customer client (PR C6, §3): ``slug``, ``name``, ``copy_contact``
    (default true) and the prospect's ``version``. Needs ``crm.manage`` (covering the prospect, decided under the lock)
    AND ``clients.manage``: without either, 403 before the body is read. 201 with the prospect as it is now and the new
    client's id. Refusals: 409 ``stale_version`` (with the prospect as it is now), ``already_converted`` (with the
    client's id for a caller who may see clients), ``prospect_lost``, ``prospect_erased``, and fleet's ``slug_taken``
    (nothing written)."""

    def get_permissions(self):
        return [IsAuthenticated(), HoldsAll("crm.manage", "clients.manage")]

    def post(self, request, pk):
        data = _valid(s.ConvertSerializer, request)
        prospect = self._prospect(request, pk)
        try:
            prospect, client = services.convert(
                request.user,
                prospect,
                slug=data["slug"],
                name=data["name"],
                copy_contact=data["copy_contact"],
                version=data.get("version"),
                request=request._request,
            )
        except StaleVersion as exc:
            current = self._detail(request, pk)
            exc.extra = {"version": current["version"], "current": current}
            raise
        body = {"prospect": self._detail(request, pk), "client": str(client.pk)}
        return _no_store(Response(body, status=status.HTTP_201_CREATED))


class ProspectByClientView(_ProspectView):
    """ "Sales history" on a client's page (PR C6, §2.5): the prospect converted into this client, when the caller may
    see it (``for_user``); 404 otherwise, the same as when there is none. fleet stays unaware of crm."""

    def get(self, request, client_id):
        prospect = visible(request.user).filter(converted_client_id=client_id).first()
        if prospect is None:
            raise NotFound
        return _no_store(Response(detail(request, prospect)))


class OptionsView(APIView):
    """The pipeline's reference data for pickers and pills: stages, lost reasons and sources (inactive ones included,
    flagged, so a prospect still on one shows its name), each with its id and version. Also the Pipeline settings'
    list (PR C7), so ``pipeline.configure`` reads it too."""

    def get_permissions(self):
        return [IsAuthenticated(), HoldsAny(*PROSPECT_READERS, "crm.assign", "pipeline.configure")]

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


# --- the pipeline's settings (PR C7) ----------------------------------------------------------------------------------

PIPELINE_LISTS = {
    # the URL's list: (the service's kind, its create serializer, its update serializer, its output serializer)
    "stages": (pipeline.STAGES, s.StageCreateSerializer, s.StageUpdateSerializer, s.StageSerializer),
    "lost-reasons": (
        pipeline.LOST_REASONS,
        s.LostReasonCreateSerializer,
        s.LostReasonUpdateSerializer,
        s.LostReasonSerializer,
    ),
    "sources": (pipeline.SOURCES, s.SourceCreateSerializer, s.SourceUpdateSerializer, s.SourceSerializer),
}


class _PipelineView(APIView):
    """Writes only, for ``pipeline.configure`` holders: checked here before the body is read or a row looked up, so
    anyone else gets 403 before any 400 or 404. The service checks it again under the actor's lock."""

    list_name = ""

    def get_permissions(self):
        return [IsAuthenticated(), HoldsAny("pipeline.configure")]

    @property
    def spec(self):
        return PIPELINE_LISTS[self.list_name]

    def _list(self) -> list:
        kind, _, _, output = self.spec
        # guard: unscoped-ok: reference data (the pipeline), the same for every CRM reader
        return output(kind.model.objects.all(), many=True).data


class PipelineCreateView(_PipelineView):
    def post(self, request):
        kind, create_serializer, _, output = self.spec
        row = pipeline.create(request.user, kind, data=_valid(create_serializer, request), request=request._request)
        return Response(output(row).data, status=status.HTTP_201_CREATED)


class PipelineDetailView(_PipelineView):
    def patch(self, request, pk):
        kind, _, update_serializer, output = self.spec
        data = _valid(update_serializer, request, partial=True)
        version = data.pop("version", None)
        # guard: unscoped-ok: reference data (the pipeline), edited by pipeline.configure holders only
        row = kind.model.objects.filter(pk=pk).first()
        if row is None:
            raise NotFound
        try:
            row = pipeline.update(request.user, kind, row, changes=data, version=version, request=request._request)
        except StaleVersion as exc:  # the actor passed every check: show them the row as it is now
            # guard: unscoped-ok: reference data (the pipeline), edited by pipeline.configure holders only
            current = output(kind.model.objects.get(pk=pk)).data
            exc.extra = {"version": current["version"], "current": current}
            raise
        return Response(output(row).data)


class PipelineOrderView(_PipelineView):
    def post(self, request):
        kind, _, _, _ = self.spec
        data = _valid(s.OrderSerializer, request)
        items = [(item["id"], item.get("version")) for item in data["items"]]
        try:
            pipeline.reorder(request.user, kind, items=items, request=request._request)
        except StaleVersion as exc:  # the list as it is now, to reload
            exc.extra = {"current": self._list()}
            raise
        return Response({"results": self._list()})


# --- activities and follow-ups (PR C2) --------------------------------------------------------------------------------


def visible_followups(user, *, deleted: bool = False):
    """Follow-ups of the prospects the caller may see (``own``: assigned to them), whoever their own assignee is. The
    follow-ups of a deleted lead are left out of every list, count and reminder; only the lead's own page (gated by
    ``crm.view_deleted``) asks for them with ``deleted=True``."""
    rows = FollowUp.objects.for_user(user, reader_key(user)).select_related("prospect", "assignee")
    return rows if deleted else rows.filter(prospect__deleted_at__isnull=True)


def _followups(rows, request) -> list:
    return s.FollowUpSerializer(rows, many=True, context={"now": timezone.now()}).data


class ProspectTimelineView(_ProspectView):
    """The prospect's timeline, newest first: what people logged and what the services recorded (its stage history,
    assignments, lost and reopened). ``?kind=note`` (or another kind) narrows it, for the Notes tab."""

    def get(self, request, pk):
        prospect = self._prospect(request, pk)
        rows = (
            ProspectActivity.objects.for_user(request.user, reader_key(request.user))
            .filter(prospect=prospect)
            .select_related("author", "assignee", "previous_assignee")
        )
        if kind := request.query_params.get("kind"):
            if kind not in ActivityKind.values:
                raise ValidationError({"kind": ["Not an activity kind."]})
            rows = rows.filter(kind=kind)
        paginator = Pages()
        page = paginator.paginate_queryset(rows.order_by("-occurred_at", "-created_at", "-id"), request, view=self)
        return _no_store(paginator.get_paginated_response(s.ActivitySerializer(page, many=True).data))


def _activity_response(result: dict, status_code=status.HTTP_201_CREATED) -> Response:
    now = timezone.now()
    followups = [row for row in (result.get("completed"), result.get("next_followup")) if row is not None]
    written = [f.pk for f in followups]
    # guard: unscoped-ok: the follow-ups this request just wrote, on a prospect the caller may manage
    found = FollowUp.objects.filter(pk__in=written).select_related("prospect", "assignee")
    rows = {row.pk: row for row in found}
    # guard: unscoped-ok: the activity this request just wrote, on a prospect the caller may manage
    activity = ProspectActivity.objects.select_related("author", "assignee", "previous_assignee").get(
        pk=result["activity"].pk
    )

    def one(row):
        return s.FollowUpSerializer(rows[row.pk], context={"now": now}).data if row is not None else None

    body = {
        "activity": s.ActivitySerializer(activity).data,
        "prospect_version": result["prospect"].version,
        "completed": one(result.get("completed")),
        "next_follow_up": one(result.get("next_followup")),
    }
    return _no_store(Response(body, status=status_code))


class ProspectActivitiesView(_ProspectView):
    """Logs a call, a WhatsApp message, a meeting, a demo or a note; optionally moves the stage, completes a follow-up
    and sets the next one in the same transaction (§2.3)."""

    def post(self, request, pk):
        data = _valid(s.ActivityCreateSerializer, request)
        stage, version = data.pop("stage", None), data.pop("version", None)
        completes = data.pop("completes", None)
        next_followup = data.pop("next_follow_up", None)
        prospect = self._prospect(request, pk)
        try:
            result = services.log_activity(
                request.user,
                prospect,
                data=data,
                stage=stage,
                version=version,
                completes=(completes["id"], completes.get("version")) if completes else None,
                next_followup=next_followup,
                request=request._request,
            )
        except StaleVersion as exc:
            current = self._detail(request, pk)
            exc.extra = {"version": current["version"], "current": current}
            raise
        return _activity_response(result)


class ProspectNotesView(_ProspectView):
    """A dated note (an activity of kind ``note``): plain text, shown as text."""

    def post(self, request, pk):
        body = _valid(s.NoteSerializer, request)["body"]
        prospect = self._prospect(request, pk)
        activity = services.add_note(request.user, prospect, body=body, request=request._request)
        # guard: unscoped-ok: the note this request just wrote, on a prospect the caller may manage
        row = ProspectActivity.objects.select_related("author", "assignee", "previous_assignee").get(pk=activity.pk)
        return _no_store(Response(s.ActivitySerializer(row).data, status=status.HTTP_201_CREATED))


class ProspectFollowUpsView(_ProspectView):
    """The prospect's follow-ups (open first, by due date; then done and cancelled, newest first), and a new one."""

    def get(self, request, pk):
        prospect = self._prospect(request, pk)
        rows = visible_followups(request.user, deleted=True).filter(prospect=prospect)
        closed = rows.exclude(done_at__isnull=True, cancelled_at__isnull=True).order_by("-updated_at", "-id")
        ordered = [*rows.open(), *closed]
        return _no_store(Response({"results": _followups(ordered, request)}))

    def post(self, request, pk):
        data = _valid(s.FollowUpCreateSerializer, request)
        prospect = self._prospect(request, pk)
        followup = services.set_followup(request.user, prospect, data=data, request=request._request)
        row = visible_followups(request.user).get(pk=followup.pk)  # on a prospect the caller sees
        return _no_store(Response(_followups([row], request)[0], status=status.HTTP_201_CREATED))


def _assigned_rows(request):
    """The follow-ups "My follow-ups" lists, before its status, tab or day: ``?assignee=`` ``me`` (default); at scope
    ``all`` also ``anyone`` or a staff user's id ("Overdue, everyone", §5.3). Always within the caller's scope."""
    rows = visible_followups(request.user)
    assignee = request.query_params.get("assignee", "me")
    if assignee == "me":
        return rows.filter(assignee=request.user)
    if rbac.effective_permissions(request.user).get(reader_key(request.user)) != ALL:
        raise ValidationError({"assignee": ["Only 'me' at your scope."]})
    if assignee == "anyone":
        return rows
    try:
        return rows.filter(assignee_id=s.serializers.UUIDField().to_internal_value(assignee))
    except s.serializers.ValidationError:
        raise ValidationError({"assignee": ["'me', 'anyone' or a staff user's id."]}) from None


class MyFollowUpsView(APIView):
    """ "My follow-ups" (§5.3): the follow-ups assigned to the caller on prospects the caller may see. ``?status=``
    ``open`` (default: upcoming, due and overdue), ``upcoming``, ``due``, ``overdue``, ``done`` or ``cancelled``;
    or (PR C5) ``?tab=`` ``overdue``, ``today``, ``upcoming`` or ``done`` (``tab_filter``), or ``?day=`` a date: the
    open ones due that Cairo day (the 7-day strip). ``?assignee=`` as ``_assigned_rows``."""

    def get_permissions(self):
        return [IsAuthenticated(), HoldsAny(*PROSPECT_READERS)]

    def get(self, request):
        params = request.query_params
        now = timezone.now()
        rows = _assigned_rows(request)
        wanted = params.get("status", "open")
        if day := params.get("day"):
            rows = rows.open().filter(due_on=_date("day", day)).order_by(*FollowUp._meta.ordering)
        elif tab := params.get("tab"):
            if tab not in TABS:
                raise ValidationError({"tab": ["One of overdue, today, upcoming, done."]})
            rows = rows.filter(tab_filter(tab, now))
            rows = rows.order_by("-done_at", "-id") if tab == DONE_TAB else rows.order_by(*FollowUp._meta.ordering)
        elif wanted == "open":
            rows = rows.open().order_by(*FollowUp._meta.ordering)
        elif wanted in (*OPEN_STATUSES, DONE, "cancelled"):
            rows = rows.filter(status_filter(wanted, now))
            closed = {DONE: "-done_at", "cancelled": "-cancelled_at"}
            rows = rows.order_by(closed[wanted], "-id") if wanted in closed else rows.order_by(*FollowUp._meta.ordering)
        else:
            raise ValidationError({"status": ["One of open, upcoming, due, overdue, done, cancelled."]})
        paginator = Pages()
        page = paginator.paginate_queryset(rows, request, view=self)
        return _no_store(paginator.get_paginated_response(_followups(page, request)))


def followup_counts(rows, now) -> dict:
    """The tab counts and the 7-day strip of ``rows`` (already scoped and narrowed to an assignee), at ``now``: each
    open tab and ``done`` as ``tab_filter`` decides it; each strip day the open follow-ups due that Cairo day."""
    tabs = rows.aggregate(**{tab: Count("id", filter=tab_filter(tab, now)) for tab in TABS})
    days = strip_days(now)
    by_day = dict(
        rows.open()
        .filter(due_on__gte=days[0], due_on__lte=days[-1])
        .order_by()
        .values_list("due_on")
        .annotate(n=Count("id"))
    )
    strip = [{"date": day.isoformat(), "count": by_day.get(day, 0), "today": day == days[0]} for day in days]
    return {"tabs": tabs, "days": strip}


class FollowUpCountsView(APIView):
    """ "My follow-ups" pills and its 7-day strip (PR C5), with the list's ``?assignee=``: counted on the caller's
    scoped follow-ups only, never on all of them (§7, §9.2)."""

    def get_permissions(self):
        return [IsAuthenticated(), HoldsAny(*PROSPECT_READERS)]

    def get(self, request):
        return _no_store(Response(followup_counts(_assigned_rows(request), timezone.now())))


REMIND_MAX = 50  # at most this many pop-up items from one poll: all of them in practice (PR C-B)
BELL_MAX = 20  # at most this many due or overdue follow-ups in the bell


class FollowUpRemindersView(APIView):
    """The header's poll (PR C5, §5.2; PR C-B), for the caller only: ``attention``, how many of MY follow-ups are due or
    overdue (the badge), ``items``, the earliest of those (the bell's list, at most ``BELL_MAX``), ``to_remind``, my due
    ones whose pop-up no panel has shown yet (``reminded_at`` empty), ALL of them (at most ``REMIND_MAX``), earliest
    first, and ``play_sound``, my own switch. The client marks each reminded (``reminded/``) once it has shown it."""

    def get_permissions(self):
        return [IsAuthenticated(), HoldsAny(*PROSPECT_READERS)]

    def get(self, request):
        now = timezone.now()
        mine = visible_followups(request.user).filter(assignee=request.user)
        needing = mine.filter(status_filter(DUE, now) | status_filter(OVERDUE, now))
        attention = needing.count()
        items = list(needing.order_by(*FollowUp._meta.ordering)[:BELL_MAX])
        due = mine.filter(status_filter(DUE, now), reminded_at__isnull=True).order_by(*FollowUp._meta.ordering)
        rows = list(due[:REMIND_MAX])
        return _no_store(
            Response(
                {
                    "attention": attention,
                    "items": _followups(items, request),
                    "to_remind": _followups(rows, request),
                    "play_sound": plays_sound(request.user),
                }
            )
        )


def plays_sound(user) -> bool:
    """My own switch "Play a sound for due follow-ups": ON until I turn it off (no row = the default)."""
    row = CrmPreference.objects.for_user(user, SELF).first()
    return True if row is None else row.play_sound


class PreferencesView(APIView):
    """My own CRM preferences (PR C-B): ``play_sound``. Read and written through ``for_user(user, SELF)`` only: nobody
    reads or sets another person's. Not audited: it is a personal setting, not a security event."""

    def get_permissions(self):
        return [IsAuthenticated(), HoldsAny(*PROSPECT_READERS)]

    def get(self, request):
        return _no_store(Response({"play_sound": plays_sound(request.user)}))

    def put(self, request):
        wanted = _valid(s.PreferencesSerializer, request)["play_sound"]
        CrmPreference.objects.for_user(request.user, SELF).update_or_create(
            user=request.user, defaults={"play_sound": wanted}
        )
        return _no_store(Response({"play_sound": wanted}))


PERIODS = {"today": 0, "3d": 2, "week": 6, "month": 29, "any": None}  # calendar days back from today (Cairo)
FEED_KINDS = (*PEOPLE_KINDS, "all")


class ActivitiesFeedView(APIView):
    """The Activities page (PR C-B; the Deal CRM's ``/activites/history/``): what people logged on leads, newest first,
    50 to a page. ``?period=`` ``today`` (default), ``3d``, ``week``, ``month`` (calendar Cairo days back from today) or
    ``any``; ``?user=`` ``all`` (default) or a person's id (who logged it); ``?lead_type=`` ``all``, ``fresh`` or
    ``cold``; ``?kind=`` ``all`` (default: everything people log) or one kind. Rows the system wrote (stage moves,
    assignments) are not in the feed. Scope: the caller's reader permission (``own``: the leads assigned to them,
    ``all``: every lead), through ``for_user``; the activities of a DELETED lead only for a holder of
    ``crm.view_deleted`` (at its own scope), as the Deleted list."""

    def get_permissions(self):
        return [IsAuthenticated(), HoldsAny(*PROSPECT_READERS)]

    def get(self, request):
        params = request.query_params
        rows = ProspectActivity.objects.for_user(request.user, reader_key(request.user))
        if "crm.view_deleted" in rbac.effective_permissions(request.user):
            deleted = deleted_leads(request.user).values("pk")
            rows = rows.filter(Q(prospect__deleted_at__isnull=True) | Q(prospect__in=deleted))
        else:
            rows = rows.filter(prospect__deleted_at__isnull=True)
        period = params.get("period", "today")
        if period not in PERIODS:
            raise ValidationError({"period": ["One of today, 3d, week, month, any."]})
        if (days := PERIODS[period]) is not None:
            first = timezone.localdate() - timedelta(days=days)
            rows = rows.filter(occurred_at__gte=timezone.make_aware(datetime.combine(first, time.min)))
        if (person := params.get("user", "all")) != "all":
            try:
                rows = rows.filter(author_id=s.serializers.UUIDField().to_internal_value(person))
            except s.serializers.ValidationError:
                raise ValidationError({"user": ["'all' or a staff user's id."]}) from None
        if (lead_type := params.get("lead_type", "all")) != "all":
            if lead_type not in Kind.values:
                raise ValidationError({"lead_type": ["One of all, fresh, cold."]})
            rows = rows.filter(prospect__kind=lead_type)
        if (kind := params.get("kind", "all")) not in FEED_KINDS:
            raise ValidationError({"kind": [f"One of {', '.join(FEED_KINDS)}."]})
        rows = rows.filter(kind=kind) if kind != "all" else rows.filter(kind__in=PEOPLE_KINDS)
        rows = rows.select_related("author", "assignee", "previous_assignee", "prospect").order_by(
            "-occurred_at", "-created_at", "-id"
        )
        paginator = Pages()
        page = paginator.paginate_queryset(rows, request, view=self)
        return _no_store(paginator.get_paginated_response(s.ActivityFeedSerializer(page, many=True).data))


class FollowUpRemindedView(APIView):
    """Marks one of MY follow-ups reminded (PR C5): ``{"show": true}`` for the first caller only, ``false`` for every
    later one (another tab, another device, a retry). A follow-up of someone else, or of a prospect the caller may not
    see, answers 404. Not audited: not a security event."""

    def get_permissions(self):
        return [IsAuthenticated(), HoldsAny(*PROSPECT_READERS)]

    def post(self, request, pk):
        followup = visible_followups(request.user).filter(pk=pk, assignee=request.user).first()
        if followup is None:
            raise NotFound
        return _no_store(Response({"show": services.mark_reminded(request.user, followup)}))


class _FollowUpWrite(APIView):
    def get_permissions(self):
        return [IsAuthenticated(), HoldsAny("crm.manage")]

    def _followup(self, request, pk) -> FollowUp:
        followup = visible_followups(request.user).filter(pk=pk).first()
        if followup is None:
            raise NotFound
        return followup

    def _write(self, request, pk, call):
        followup = self._followup(request, pk)
        try:
            call(followup)
        except StaleVersion as exc:
            current = _followups([self._followup(request, pk)], request)[0]
            exc.extra = {"version": current["version"], "current": current}
            raise
        return _no_store(Response(_followups([self._followup(request, pk)], request)[0]))


class FollowUpCompleteView(_FollowUpWrite):
    def post(self, request, pk):
        version = _valid(s.VersionSerializer, request).get("version")
        return self._write(
            request,
            pk,
            lambda f: services.complete_followup(request.user, f, version=version, request=request._request),
        )


class FollowUpCancelView(_FollowUpWrite):
    def post(self, request, pk):
        version = _valid(s.VersionSerializer, request).get("version")
        return self._write(
            request,
            pk,
            lambda f: services.cancel_followup(request.user, f, version=version, request=request._request),
        )


class FollowUpRescheduleView(_FollowUpWrite):
    def post(self, request, pk):
        data = _valid(s.RescheduleSerializer, request)
        return self._write(
            request,
            pk,
            lambda f: services.reschedule_followup(
                request.user,
                f,
                due_on=data["due_on"],
                due_time=data.get("due_time"),
                version=data.get("version"),
                request=request._request,
            ),
        )


# --- PR C-A: sub-list counts, the lists' actions, duplicate cases, the rotation settings (§12)
# ----------------------------


def _can(user, key: str) -> bool:
    return key in rbac.effective_permissions(user)


class ProspectListsView(_ProspectView):
    """The sidebar's counts in ONE call: All, Fresh, Cold, Mine, Rotated, Archived, Duplicate and Deleted, each the
    size of
    the list it opens (the open leads of the work lists; every stage for Archived and Deleted; the open cases for
    Duplicate). A list the caller may not open is ``null``, so the sidebar leaves it out. Never a search or a filter."""

    def get(self, request):
        user = request.user
        work = visible(user).live().order_by()
        open_work = work.exclude(stage_id__in=[WON, LOST])
        counts = open_work.aggregate(
            all=Count("id"),
            fresh=Count("id", filter=Q(kind="fresh")),
            cold=Count("id", filter=Q(kind="cold")),
            mine=Count("id", filter=Q(assignee=user)),
        )
        counts["archived"] = visible(user).filter(archived_at__isnull=False).order_by().count()
        counts["rotated"] = (
            rotated_leads(user).exclude(stage_id__in=[WON, LOST]).order_by().count()
            if _can(user, "crm.view_rotated")
            else None
        )
        counts["deleted"] = deleted_leads(user).order_by().count() if _can(user, "crm.view_deleted") else None
        counts["duplicate"] = (
            duplicates.cases(user).filter(status="open").count() if _can(user, "crm.duplicates") else None
        )
        return _no_store(Response(counts))


class _ListAction(APIView):
    """One action of the lead lists on up to 50 explicitly named leads, all or nothing. The permission is checked before
    the body is read (403 first); a lead the caller's scope for it does not reach answers 404 for the whole request."""

    permission_key = ""
    serializer_class = s.BulkActionSerializer

    def get_permissions(self):
        return [IsAuthenticated(), HoldsAny(self.permission_key)]

    def items(self, request) -> tuple[dict, list[tuple]]:
        data = _valid(self.serializer_class, request)
        items = [(item["id"], item.get("version")) for item in data["items"]]
        wanted = {pk for pk, _ in items}
        if Prospect.objects.for_user(request.user, self.permission_key).filter(pk__in=wanted).count() != len(wanted):
            raise NotFound
        return data, items


class ProspectArchiveView(_ListAction):
    permission_key = "crm.archive"

    def post(self, request):
        _, items = self.items(request)
        rows = lists.archive(request.user, items, request=request._request)
        return _no_store(Response({"archived": len(rows)}))


class ProspectUnarchiveView(_ListAction):
    permission_key = "crm.archive"

    def post(self, request):
        _, items = self.items(request)
        rows = lists.unarchive(request.user, items, request=request._request)
        return _no_store(Response({"unarchived": len(rows)}))


class ProspectDeleteView(_ListAction):
    permission_key = "crm.delete"

    def post(self, request):
        _, items = self.items(request)
        rows = lists.delete(request.user, items, request=request._request)
        return _no_store(Response({"deleted": len(rows)}))


class ProspectRestoreView(_ListAction):
    permission_key = "crm.restore"

    def post(self, request):
        _, items = self.items(request)
        rows = lists.restore(request.user, items, request=request._request)
        return _no_store(Response({"restored": len(rows)}))


class ProspectPurgeView(_ListAction):
    permission_key = "crm.purge"
    serializer_class = s.PurgeSerializer

    def post(self, request):
        data, items = self.items(request)
        count = lists.purge(request.user, items, confirm=data["confirm"], request=request._request)
        return _no_store(Response({"purged": count}))


def _case_row(user, case: DuplicateCase) -> dict:
    leads = duplicates.leads_of(user, case).select_related("assignee").order_by("created_at", "id")
    return {
        "id": str(case.pk),
        "status": case.status,
        "version": case.version,
        "created_at": case.created_at,
        "resolved_at": case.resolved_at,
        "primary_id": str(case.primary_id) if case.primary_id else None,
        "leads": [
            {
                "id": str(lead.pk),
                "name": lead.name,
                "brand_name": lead.brand_name,
                "subject": lead.subject,
                "stage": lead.stage_id,
                "assignee_name": lead.assignee.name if lead.assignee_id else None,
                "created_at": lead.created_at,
                "is_primary": lead.pk == case.primary_id,
            }
            for lead in leads
        ],
    }


class _DuplicatesView(APIView):
    def get_permissions(self):
        return [IsAuthenticated(), HoldsAny("crm.duplicates")]


class DuplicateCasesView(_DuplicatesView):
    """The duplicate cases (open by default; ``?status=`` another), each with its leads: name, brand, subject, stage and
    assignee, never a contact."""

    def get(self, request):
        wanted = request.query_params.get("status", "open")
        if wanted not in DuplicateCase.Status.values:
            raise ValidationError({"status": [f"One of {', '.join(DuplicateCase.Status.values)}."]})
        paginator = Pages()
        page = paginator.paginate_queryset(duplicates.cases(request.user).filter(status=wanted), request, view=self)
        return _no_store(paginator.get_paginated_response([_case_row(request.user, case) for case in page]))


class DuplicateScanView(_DuplicatesView):
    def post(self, request):
        return _no_store(Response(duplicates.scan(request.user, request=request._request)))


class DuplicateResolveView(_DuplicatesView):
    def post(self, request, pk):
        data = _valid(s.ResolveSerializer, request)
        case = duplicates.resolve(
            request.user,
            pk,
            resolution=data["resolution"],
            version=data.get("version"),
            primary_id=data.get("primary_id"),
            lead_ids=data.get("lead_ids", ()),
            assignee_id=data.get("assignee"),
            request=request._request,
        )
        return _no_store(Response({"id": str(case.pk), "status": case.status}))


class RotationSettingsView(APIView):
    """The rotation's switch and minutes (``crm.rotation_settings``): OFF by default."""

    def get_permissions(self):
        return [IsAuthenticated(), HoldsAny("crm.rotation_settings")]

    @staticmethod
    def _body(row) -> dict:
        return {
            "rotation_enabled": row.rotation_enabled,
            "rotation_minutes": row.rotation_minutes,
            "version": row.version,
        }

    def get(self, request):
        return _no_store(Response(self._body(rotation.read_settings(request.user))))

    def patch(self, request):
        data = _valid(s.RotationSettingsSerializer, request)
        row = rotation.update_settings(
            request.user,
            enabled=data["rotation_enabled"],
            minutes=data["rotation_minutes"],
            version=data.get("version"),
            request=request._request,
        )
        return _no_store(Response(self._body(row)))
