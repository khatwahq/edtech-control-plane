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
| ``/api/crm/activity/``, ``/api/crm/activity/summary/``, ``/api/crm/today/`` | crm.view or crm.manage | | |
| ``/api/crm/prospects/move/`` (bulk, at most 50, to an open stage) | | crm.manage | |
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
| ``/api/crm/prospects/<id>/convert/`` (PR C6) | | crm.manage and clients.manage | |
| ``/api/crm/prospects/by-client/<client id>/`` (PR C6, "Sales history") | crm.view or crm.manage | | |

Activities and follow-ups follow their prospect: found through ``for_user`` under the same reader permission, so one
of a prospect the caller may not see answers 404. No answer about them carries a contact.

No answer but the reveal's carries a contact: lists none, the detail masked. The reveal and the lookup share one
per-user budget; a create or edit that sets a contact (the duplicate check) has its own (``throttles``). A refused
reveal or duplicate check is recorded as refused. There is no DELETE: a prospect is lost, converted or erased.
"""

from __future__ import annotations

from datetime import date
from math import ceil

from django.db.models import Case, Count, Exists, F, IntegerField, OuterRef, Q, Subquery, Sum, When
from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import NotFound, PermissionDenied, Throttled, ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import SAFE_METHODS, BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.models import StaffUser
from core.periods import parse_period
from core.querysets import ALL
from fleet.models import CLIENT_READERS
from rbac import services as rbac

from . import feed, pipeline, sales_today, services
from . import serializers as s
from .exceptions import StaleVersion
from .models import (
    CONTACT_FIELDS,
    CONTACT_KINDS,
    DONE,
    DONE_TAB,
    DUE,
    LOST,
    OPEN_STATUSES,
    OUTCOMES,
    OVERDUE,
    PEOPLE_KINDS,
    PROSPECT_READERS,
    TABS,
    UPCOMING,
    WON,
    ActivityKind,
    FollowUp,
    LostReason,
    Priority,
    Prospect,
    ProspectActivity,
    Source,
    Stage,
    status_filter,
    strip_days,
    tab_filter,
    week_of,
)
from .services import reader_key, visible_followups
from .throttles import DuplicateCheckThrottle, RevealThrottle

SEARCH_MAX = 100
TOMORROW_MAX = 5  # follow-ups of tomorrow beside Sales Today
_PRIORITY = Case(
    When(priority=Priority.HIGH, then=3), When(priority=Priority.MEDIUM, then=2), default=1,
    output_field=IntegerField(),
)  # fmt: skip
# the list's sorts (§7); a prospect with no activity yet sorts last either way
SORTS = {
    "created_at": (F("created_at").asc(),),
    "-created_at": (F("created_at").desc(),),
    "name": (F("name").asc(),),
    "-name": (F("name").desc(),),
    "last_activity_at": (F("last_activity_at").asc(nulls_last=True),),
    "-last_activity_at": (F("last_activity_at").desc(nulls_last=True),),
    # the next open follow-up's due date and time (``with_next_followup``); a prospect with none sorts last
    "next_follow_up": (F("next_due_on").asc(nulls_last=True), F("next_due_time").asc(nulls_first=True)),
    "-next_follow_up": (F("next_due_on").desc(nulls_last=True), F("next_due_time").desc(nulls_last=True)),
    "priority": (_PRIORITY.asc(),),  # low first
    "-priority": (_PRIORITY.desc(),),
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


def visible(user):
    return Prospect.objects.for_user(user, reader_key(user)).select_related(
        "assignee", "created_by", "converted_client", "package"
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


def _throttle(request, view, budget) -> None:
    """One request against a contact budget: raises ``Throttled`` (429) when it is spent. The body says in how many
    seconds the next one is accepted (``retry_after``), as the header does."""
    throttle = budget()
    if not throttle.allow_request(request, view):
        wait = throttle.wait()
        refused = Throttled(wait=wait)
        if wait is not None:
            refused.extra = {"retry_after": max(1, ceil(wait))}
        raise refused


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


NEXT_TODAY = "today"
NEXT_STATUSES = ("none", UPCOMING, DUE, OVERDUE, NEXT_TODAY)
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


def _due_today(now):
    """An open follow-up due on the Cairo day, whatever its time or status."""
    return Exists(_open_followups().filter(due_on=timezone.localdate(now)))


def _next_status(prospects, wanted: str, now):
    """§7's "next follow-up status": ``none`` (no open follow-up: "No next step"), ``overdue`` (one is overdue),
    ``due`` (one is due, none overdue) or ``upcoming`` (every open one is still upcoming).
    ``today`` is a day, not a status: a lead with an open follow-up due today (Cairo), also when that one or another is
    already overdue, which ``due`` leaves out."""
    if wanted not in NEXT_STATUSES:
        raise ValidationError({"next": [f"One of {', '.join(NEXT_STATUSES)}."]})
    if wanted == NEXT_TODAY:
        return prospects.filter(_due_today(now))
    has = {status: Exists(_open_followups().filter(status_filter(status, now))) for status in (DUE, OVERDUE)}
    if wanted == "none":
        return prospects.filter(~Exists(_open_followups()))
    if wanted == OVERDUE:
        return prospects.filter(has[OVERDUE])
    if wanted == DUE:
        return prospects.filter(has[DUE] & ~has[OVERDUE])
    return prospects.filter(Exists(_open_followups()) & ~has[DUE] & ~has[OVERDUE])


def _contacted():
    """Someone called, messaged or met the lead (``CONTACT_KINDS``); a note alone is not that."""
    # guard: unscoped-ok: a correlated subquery over the activities of prospects already narrowed by for_user
    return Exists(ProspectActivity.objects.filter(prospect=OuterRef("pk"), kind__in=CONTACT_KINDS))


def row_facts(prospects, now) -> dict:
    """What a page of the list shows beside its prospects, in three queries whatever the page's size: the last thing a
    person did on each, its next open follow-up, and which of them anybody was ever in touch with."""
    ids = [prospect.pk for prospect in prospects]
    # guard: unscoped-ok: activities and follow-ups of the prospects of a page found through for_user
    done = ProspectActivity.objects.filter(prospect_id__in=ids)
    newest = done.filter(kind__in=PEOPLE_KINDS).select_related("author")
    newest = newest.order_by("prospect_id", "-occurred_at", "-created_at", "-id").distinct("prospect_id")
    # guard: unscoped-ok: as above, the open follow-ups of those prospects
    steps = FollowUp.objects.filter(prospect_id__in=ids).open()
    steps = steps.order_by("prospect_id", "due_on", F("due_time").asc(nulls_first=True), "created_at", "id")
    contacted = done.filter(kind__in=CONTACT_KINDS).order_by().values_list("prospect_id", flat=True).distinct()
    return {
        "now": now,
        "actions": {row.prospect_id: row for row in newest},
        "steps": {row.prospect_id: row for row in steps.distinct("prospect_id")},
        "contacted": set(contacted),
    }


def _date(name: str, value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValidationError({name: ["A date, YYYY-MM-DD."]}) from None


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
        if priority := params.get("priority"):
            if priority not in Priority.values:
                raise ValidationError({"priority": [f"One of {', '.join(Priority.values)}."]})
            prospects = prospects.filter(priority=priority)
        for name, lookup in DATE_FILTERS.items():
            if value := params.get(name):
                prospects = prospects.filter(**{lookup: _date(name, value)})
        return prospects

    def get(self, request):
        params = request.query_params
        prospects = self.narrow(request, visible(request.user))
        if stage := params.get("stage"):
            prospects = prospects.filter(stage_id=stage)
        elif params.get("include_closed") != "true" and not params.get("lost_reason"):
            prospects = prospects.exclude(stage_id__in=[WON, LOST])  # §6: lost and converted have their own pills
        now = timezone.now()
        if wanted := params.get("next"):
            prospects = _next_status(prospects, wanted, now)
        if params.get("never_contacted") == "true":
            prospects = prospects.filter(~_contacted())
        sort = params.get("sort", "-created_at")
        if sort not in SORTS:
            raise ValidationError({"sort": [f"One of {', '.join(SORTS)}."]})
        prospects = with_next_followup(prospects).order_by(*SORTS[sort], "id")
        paginator = Pages()
        page = paginator.paginate_queryset(prospects, request, view=self)
        rows = s.ProspectRowSerializer(page, many=True, context=row_facts(page, now)).data
        return _no_store(paginator.get_paginated_response(rows))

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
                _throttle(request, self, DuplicateCheckThrottle)
            except Throttled:
                services.record_throttled("crm.prospect_created", request._request, request.user)
                raise
        prospect = services.create_prospect(request.user, data=data, request=request._request, **kwargs)
        # guard: unscoped-ok: the row this request just created (the creator may have assigned it away)
        created = Prospect.objects.select_related("assignee", "package").get(pk=prospect.pk)
        return Response(s.ProspectSerializer(created).data, status=status.HTTP_201_CREATED)


class ProspectCountsView(_ProspectView):
    """The list's pill counts in one answer (§6, §7), on the caller's scoped queryset (§9.2), never on all prospects.
    The search and the drawer's filters apply (``ProspectListView.narrow``); the pills' own filters (stage, next
    follow-up status, closed stages) do not, since each pill sets them. ``stages``: every stage's slug with its count;
    ``open``: "All open"; ``mine``: open and assigned to the caller; ``no_next_step``: open with no open follow-up;
    ``due_today``: open, as ``?next=today`` lists them; ``overdue``: open, as ``?next=overdue``;
    ``never_contacted``: open, as ``?never_contacted=true``. ``pipeline_totals`` (§2.8): the estimates of the ``open``
    leads, one row per currency (``currency``, ``amount_minor``, ``leads``: how many have one), never added together; a
    lost or converted lead is in none.

    ``board=true`` (PR C4, the board's column headers): the board has no pills, its columns are the stages, so the
    drawer's next follow-up status applies to the counts too, as it does to each column's cards."""

    def get(self, request):
        now = timezone.now()
        rows = ProspectListView.narrow(request, visible(request.user)).order_by()
        if request.query_params.get("board") == "true" and (wanted := request.query_params.get("next")):
            rows = _next_status(rows, wanted, now)
        by_stage = dict(rows.values_list("stage_id").annotate(n=Count("id")).values_list("stage_id", "n"))
        # guard: unscoped-ok: reference data (the pipeline's stages), the same for every CRM reader
        stages = {slug: by_stage.get(slug, 0) for slug in Stage.objects.values_list("slug", flat=True)}
        open_rows = rows.exclude(stage_id__in=[WON, LOST])
        totals = open_rows.aggregate(
            open=Count("id"),
            mine=Count("id", filter=Q(assignee=request.user)),
            no_next_step=Count("id", filter=~Exists(_open_followups())),
            due_today=Count("id", filter=_due_today(now)),
            overdue=Count("id", filter=Exists(_open_followups().filter(status_filter(OVERDUE, now)))),
            never_contacted=Count("id", filter=~_contacted()),
        )
        estimates = (
            open_rows.filter(estimate_minor__isnull=False)
            .values("estimate_currency")
            .annotate(amount=Sum("estimate_minor"), leads=Count("id"))
            .order_by("estimate_currency")
        )
        pipeline = [
            {"currency": row["estimate_currency"], "amount_minor": int(row["amount"]), "leads": row["leads"]}
            for row in estimates
        ]
        return _no_store(Response({"stages": stages, **totals, "pipeline_totals": pipeline}))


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
                _throttle(request, self, DuplicateCheckThrottle)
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


class ProspectBulkStageView(_ProspectView):
    """Moves up to 50 explicitly listed prospects to one open stage: all or nothing. Any prospect the caller may not
    see answers 404 for the whole request, without saying which. Lost needs a reason and converted a client, so
    neither is a stage to move to here."""

    def post(self, request):
        data = _valid(s.BulkStageSerializer, request)
        items = [(item["id"], item.get("version")) for item in data["items"]]
        wanted = {pk for pk, _ in items}
        if visible(request.user).filter(pk__in=wanted).count() != len(wanted):
            raise NotFound
        moved = services.change_stages(request.user, items, stage=data["stage"], request=request._request)
        return Response({"moved": len(moved)})


class ProspectLookupView(_ProspectView):
    """Exact match on a phone number (in phone or WhatsApp) or an email address, among the prospects the caller may
    see. The value travels in the body; the answer is the list form (no contact data). Throttled with the reveal."""

    write_permission = ""

    def get_permissions(self):
        return [IsAuthenticated(), HoldsAny(*self.read_permissions)]

    def post(self, request):
        data = _valid(s.LookupSerializer, request)
        _throttle(request, self, RevealThrottle)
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
            _throttle(request, self, RevealThrottle)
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
    list (PR C7), so ``pipeline.configure`` reads it too. ``packages`` (§2.8): the id and name of each package that is
    not archived, for the lead's form, so only for ``crm.manage``; empty for anyone else."""

    def get_permissions(self):
        return [IsAuthenticated(), HoldsAny(*PROSPECT_READERS, "crm.assign", "pipeline.configure")]

    def get(self, request):
        packages = []
        if "crm.manage" in rbac.effective_permissions(request.user):
            rows = services.packages().filter(archived_at__isnull=True)
            packages = [{"id": str(pk), "name": name} for pk, name in rows.values_list("pk", "name")]
        return Response(
            {
                "packages": packages,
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


def _seller(request, value: str):
    """A seller's id from the query: ``me``, or anyone's for a reader at scope ``all`` (as the list's ``assignee``)."""
    if value == "me":
        return request.user.pk
    if rbac.effective_permissions(request.user).get(reader_key(request.user)) != ALL:
        raise ValidationError({"seller": ["Only 'me' at your scope."]})
    try:
        return s.serializers.UUIDField().to_internal_value(value)
    except s.serializers.ValidationError:
        raise ValidationError({"seller": ["'me' or a staff user's id."]}) from None


def _one_of(params, name: str, allowed) -> str:
    value = params.get(name, "")
    if value and value not in allowed:
        raise ValidationError({name: [f"One of {', '.join(sorted(allowed))}."]})
    return value


class SalesTodayView(APIView):
    """The leads to work on today (``crm.sales_today``), each group with its whole count and its first rows, the
    list's own; ``next_follow_up`` is the follow-up that put the lead there. ``?assignee=`` as ``_assigned_rows``:
    the person of the follow-up, and for the leads never contacted the lead's own."""

    def get_permissions(self):
        return [IsAuthenticated(), HoldsAny(*PROSPECT_READERS)]

    def get(self, request):
        now = timezone.now()
        steps, leads = _assigned_rows(request), visible(request.user)
        if (assignee := request.query_params.get("assignee", "me")) != "anyone":
            leads = ProspectListView._by_assignee(request, leads, assignee)
        found = sales_today.groups(steps, leads, now)
        shown = {name: found[name][: sales_today.GROUP_MAX] for name in ("overdue", "today", "never_contacted")}
        pairs = [pair for rows in shown.values() for pair in rows]
        prospects = {row.pk: row for row in visible(request.user).filter(pk__in=[lead for lead, _ in pairs])}
        facts = row_facts(prospects.values(), now)
        chosen = {step.pk: step for step in steps.filter(pk__in=[step for _, step in pairs if step is not None])}
        facts["steps"] = {step.prospect_id: step for step in chosen.values()}
        rows = {name: [prospects[lead] for lead, _ in pairs] for name, pairs in shown.items()}
        coming = sales_today.tomorrow(steps, now)
        answer = {
            "date": timezone.localtime(now).date().isoformat(),
            "done": found["done"],
            "to_go": sum(len(found[name]) for name in shown),
            "groups": {
                name: {
                    "count": len(found[name]),
                    "results": s.ProspectRowSerializer(page, many=True, context=facts).data,
                }
                for name, page in rows.items()
            },
            "tomorrow": {"count": coming.count(), "results": _followups(coming[:TOMORROW_MAX], request)},
        }
        return _no_store(Response(answer))


class CrmActivityView(APIView):
    """Every action on the leads the caller may see, newest first (``crm.feed``). Filters: ``seller``, ``kind`` (any,
    also what the services recorded), ``outcome``, ``stage`` (the lead's now), ``period`` with ``from`` and ``to``.
    ``days``: each day of the page with its count over the whole filtered list."""

    def get_permissions(self):
        return [IsAuthenticated(), HoldsAny(*PROSPECT_READERS)]

    def get(self, request):
        params = request.query_params
        outcomes = {word for words in OUTCOMES.values() for word in words}
        rows = feed.actions(
            request.user,
            reader_key(request.user),
            author=_seller(request, params["seller"]) if params.get("seller") else None,
            kind=_one_of(params, "kind", ActivityKind.values),
            outcome=_one_of(params, "outcome", outcomes),
            stage=params.get("stage", ""),
            period=parse_period(params),
        )
        paginator = Pages()
        page = paginator.paginate_queryset(rows, request, view=self)
        answer = paginator.get_paginated_response(s.FeedSerializer(page, many=True).data)
        answer.data["days"] = feed.day_counts(rows, page)
        return _no_store(answer)


class CrmActivitySummaryView(APIView):
    """What the sellers did today and since Saturday (``crm.feed.summary``)."""

    def get_permissions(self):
        return [IsAuthenticated(), HoldsAny(*PROSPECT_READERS)]

    def get(self, request):
        return _no_store(Response(feed.summary(request.user, reader_key(request.user))))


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
        next_followup, lost = data.pop("next_follow_up", None), data.pop("lost", None)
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
                lost=lost,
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
        rows = visible_followups(request.user).filter(prospect=prospect)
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
    open tab and ``done`` as ``tab_filter`` decides it; each strip day the open follow-ups due that Cairo day.
    ``demos``: ``this_week``, the demos due in the Cairo week ``from``..``to`` (``week_of``), done ones included and
    cancelled ones not; ``next``, the earliest open one not overdue (its date, time and status only), or null."""
    first, last = week_of(timezone.localdate(now))
    demo = Q(kind=FollowUp.Kind.DEMO)
    in_week = demo & Q(due_on__gte=first, due_on__lte=last, cancelled_at__isnull=True)
    tabs = rows.aggregate(
        demos_this_week=Count("id", filter=in_week), **{tab: Count("id", filter=tab_filter(tab, now)) for tab in TABS}
    )
    this_week = tabs.pop("demos_this_week")
    upcoming = rows.open().filter(demo).exclude(status_filter(OVERDUE, now)).order_by(*FollowUp._meta.ordering)
    next_demo = upcoming.values_list("due_on", "due_time").first()
    demos = {
        "from": first.isoformat(),
        "to": last.isoformat(),
        "this_week": this_week,
        "next": s.due_facts(*next_demo, now) if next_demo else None,
    }
    days = strip_days(now)
    by_day = dict(
        rows.open()
        .filter(due_on__gte=days[0], due_on__lte=days[-1])
        .order_by()
        .values_list("due_on")
        .annotate(n=Count("id"))
    )
    strip = [{"date": day.isoformat(), "count": by_day.get(day, 0), "today": day == days[0]} for day in days]
    return {"tabs": tabs, "days": strip, "demos": demos}


class FollowUpCountsView(APIView):
    """ "My follow-ups" pills, its 7-day strip (PR C5) and its demos, with the list's ``?assignee=``: counted on the
    caller's scoped follow-ups only, never on all of them (§7, §9.2)."""

    def get_permissions(self):
        return [IsAuthenticated(), HoldsAny(*PROSPECT_READERS)]

    def get(self, request):
        return _no_store(Response(followup_counts(_assigned_rows(request), timezone.now())))


REMIND_MAX = 5  # at most this many toasts from one poll


class FollowUpRemindersView(APIView):
    """The sidebar's poll (PR C5, §5.2), for the caller only: ``attention``, how many of MY follow-ups are due or
    overdue (the badge), and ``to_remind``, my due ones whose toast no panel has shown yet (``reminded_at`` empty), at
    most five, earliest first. The client marks each reminded (``reminded/``) before it shows a toast."""

    def get_permissions(self):
        return [IsAuthenticated(), HoldsAny(*PROSPECT_READERS)]

    def get(self, request):
        now = timezone.now()
        mine = visible_followups(request.user).filter(assignee=request.user)
        attention = mine.filter(status_filter(DUE, now) | status_filter(OVERDUE, now)).count()
        due = mine.filter(status_filter(DUE, now), reminded_at__isnull=True).order_by(*FollowUp._meta.ordering)
        rows = list(due[:REMIND_MAX])
        return _no_store(Response({"attention": attention, "to_remind": _followups(rows, request)}))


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
