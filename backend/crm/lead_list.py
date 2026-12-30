"""The leads list's queryset: its filters, saved views, sorts and scope (docs/design/crm.md §7, §12). One place, read by
the list (``views.ProspectListView``), its counts, the board and the export (``services.leads_as_listed``), so that a
file and the list never differ in what they hold or in its order. ``params`` is a mapping of strings, as in a URL."""

from __future__ import annotations

from datetime import date

from django.db.models import Case, Exists, F, IntegerField, OuterRef, Q, Subquery, When
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import ValidationError

from core.querysets import ALL
from rbac import services as rbac

from .models import (
    CONTACT_KINDS,
    DUE,
    LOST,
    OVERDUE,
    PEOPLE_KINDS,
    UPCOMING,
    WON,
    FollowUp,
    Priority,
    Prospect,
    ProspectActivity,
    status_filter,
)
from .services import reader_key

SEARCH_MAX = 100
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


def visible(user):
    return Prospect.objects.for_user(user, reader_key(user)).select_related(
        "assignee", "created_by", "converted_client", "package"
    )


NEXT_TODAY = "today"
NEXT_STATUSES = ("none", UPCOMING, DUE, OVERDUE, NEXT_TODAY)
DATE_FILTERS = {  # a Cairo date, inclusive on both ends (§7: created between, last activity between)
    "created_from": "created_at__date__gte",
    "created_to": "created_at__date__lte",
    "activity_from": "last_activity_at__date__gte",
    "activity_to": "last_activity_at__date__lte",
}


def open_followups():
    # guard: unscoped-ok: a correlated subquery over the follow-ups of prospects already narrowed by for_user
    return FollowUp.objects.filter(prospect=OuterRef("pk")).open()


def with_next_followup(prospects):
    """Each prospect's next open follow-up (the earliest due: by date, an untimed one first), as ``next_due_on`` and
    ``next_due_time``, for the list's column and its sort."""
    earliest = open_followups().order_by("due_on", F("due_time").asc(nulls_first=True), "created_at", "id")
    return prospects.annotate(
        next_due_on=Subquery(earliest.values("due_on")[:1]),
        next_due_time=Subquery(earliest.values("due_time")[:1]),
    )


def due_today(now):
    """An open follow-up due on the Cairo day, whatever its time or status."""
    return Exists(open_followups().filter(due_on=timezone.localdate(now)))


def next_status(prospects, wanted: str, now):
    """§7's "next follow-up status": ``none`` (no open follow-up: "No next step"), ``overdue`` (one is overdue),
    ``due`` (one is due, none overdue) or ``upcoming`` (every open one is still upcoming).
    ``today`` is a day, not a status: a lead with an open follow-up due today (Cairo), also when that one or another is
    already overdue, which ``due`` leaves out."""
    if wanted not in NEXT_STATUSES:
        raise ValidationError({"next": [f"One of {', '.join(NEXT_STATUSES)}."]})
    if wanted == NEXT_TODAY:
        return prospects.filter(due_today(now))
    has = {status: Exists(open_followups().filter(status_filter(status, now))) for status in (DUE, OVERDUE)}
    if wanted == "none":
        return prospects.filter(~Exists(open_followups()))
    if wanted == OVERDUE:
        return prospects.filter(has[OVERDUE])
    if wanted == DUE:
        return prospects.filter(has[DUE] & ~has[OVERDUE])
    return prospects.filter(Exists(open_followups()) & ~has[DUE] & ~has[OVERDUE])


def contacted_ever():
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


def a_date(name: str, value: str) -> date:
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ValidationError({name: ["A date, YYYY-MM-DD."]}) from None


def narrow(user, params, prospects):
    """The search and the drawer's filters that are not the pills' own (§7): source, assignee, subject, lost
    reason, created between, last activity between. Every one runs on the caller's scoped queryset."""
    if source := params.get("source"):
        prospects = prospects.filter(source_id=source)
    if assignee := params.get("assignee"):
        prospects = _by_assignee(user, prospects, assignee)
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
            prospects = prospects.filter(**{lookup: a_date(name, value)})
    return prospects


def _by_assignee(user, prospects, assignee: str):
    if assignee == "me":
        return prospects.filter(assignee=user)
    # 'unassigned' and a person: only at scope 'all' (§9.2); under 'own' every visible prospect is the caller's
    if rbac.effective_permissions(user).get(reader_key(user)) != ALL:
        raise ValidationError({"assignee": ["Only 'me' at your scope."]})
    if assignee == "unassigned":
        return prospects.filter(assignee__isnull=True)
    try:
        return prospects.filter(assignee_id=serializers.UUIDField().to_internal_value(assignee))
    except serializers.ValidationError:
        raise ValidationError({"assignee": ["'me', 'unassigned' or a staff user's id."]}) from None


def listed(user, params, now):
    """The leads the list shows ``user`` for ``params``, in its order, whole: the caller takes a page or a limit."""
    prospects = narrow(user, params, visible(user))
    if stage := params.get("stage"):
        prospects = prospects.filter(stage_id=stage)
    elif params.get("include_closed") != "true" and not params.get("lost_reason"):
        prospects = prospects.exclude(stage_id__in=[WON, LOST])  # §6: lost and converted have their own pills
    if wanted := params.get("next"):
        prospects = next_status(prospects, wanted, now)
    if params.get("never_contacted") == "true":
        prospects = prospects.filter(~contacted_ever())
    sort = params.get("sort", "-created_at")
    if sort not in SORTS:
        raise ValidationError({"sort": [f"One of {', '.join(SORTS)}."]})
    return with_next_followup(prospects).order_by(*SORTS[sort], "id")
