"""Every action on every lead (docs/design/crm.md §12, Screen 73): the feed, and what each seller did today and this
week. Read only, on the caller's scoped querysets: under ``own``, the actions on the leads assigned to them. The feed's
query is here alone (``listed``), read by its page and by its file (``services.activity_as_listed``).

An **action** is what a person logged (``PEOPLE_KINDS``). A stage it moved the lead to is on the action itself; a move
without an action (the board, a bulk move) is listed only when its own kind is asked for.

The **week** of the figures starts on Saturday, as the sellers count it; days are Cairo days."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, time, timedelta

from django.db.models import Count, Q
from django.utils import timezone
from rest_framework import serializers
from rest_framework.exceptions import ValidationError

from accounts.models import StaffUser
from core.periods import parse_period
from core.querysets import ALL
from rbac import services as rbac

from .models import (
    CONTACT_KINDS,
    OUTCOMES,
    OVERDUE,
    PEOPLE_KINDS,
    ActivityKind,
    FollowUp,
    ProspectActivity,
    status_filter,
)
from .services import reader_key

# a call that reached the lead: every result but these
NOT_REACHED = ("no_answer", "busy", "wrong_number")
SATURDAY = 5  # date.weekday()
FIGURES = (
    "calls_today", "answered_today", "whatsapp_today", "meetings_today", "calls_week", "leads_contacted_week",
    "followups_done_week", "followups_overdue",
)  # fmt: skip


def _now() -> datetime:
    return timezone.now()


def week_start(day: date) -> date:
    return day - timedelta(days=(day.weekday() - SATURDAY) % 7)


def midnight(day: date) -> datetime:
    """The first moment of a Cairo day."""
    return timezone.make_aware(datetime.combine(day, time.min))


def actions(user, key: str, *, author=None, kind="", outcome="", stage="", period=None):
    """The actions the caller may see, newest first. ``author``: a seller's id; ``stage``: the lead's stage now;
    ``period``: a ``core.periods.Period``."""
    rows = ProspectActivity.objects.for_user(user, key).select_related("author", "prospect")
    rows = rows.filter(kind=kind) if kind else rows.filter(kind__in=PEOPLE_KINDS)
    if author is not None:
        rows = rows.filter(author_id=author)
    if outcome:
        rows = rows.filter(outcome=outcome)
    if stage:
        rows = rows.filter(prospect__stage_id=stage)
    if period is not None:
        if period.first is not None:
            rows = rows.filter(occurred_at__gte=midnight(period.first))
        rows = rows.filter(occurred_at__lt=midnight(period.last + timedelta(days=1)))
    return rows.order_by("-occurred_at", "-created_at", "-id")


def _seller(user, value: str):
    """A seller's id from the query: ``me``, or anyone's for a reader at scope ``all`` (as the list's ``assignee``)."""
    if value == "me":
        return user.pk
    if rbac.effective_permissions(user).get(reader_key(user)) != ALL:
        raise ValidationError({"seller": ["Only 'me' at your scope."]})
    try:
        return serializers.UUIDField().to_internal_value(value)
    except serializers.ValidationError:
        raise ValidationError({"seller": ["'me' or a staff user's id."]}) from None


def _one_of(params, name: str, allowed) -> str:
    value = params.get(name, "")
    if value and value not in allowed:
        raise ValidationError({name: [f"One of {', '.join(sorted(allowed))}."]})
    return value


def listed(user, params):
    """The feed ``user`` gets for ``params`` (a mapping of strings, as in a URL), whole: the caller takes a page or a
    limit. A bad filter is a ``ValidationError``."""
    return actions(
        user,
        reader_key(user),
        author=_seller(user, params["seller"]) if params.get("seller") else None,
        kind=_one_of(params, "kind", ActivityKind.values),
        outcome=_one_of(params, "outcome", {word for words in OUTCOMES.values() for word in words}),
        stage=params.get("stage", ""),
        period=parse_period(params),
    )


def day_counts(rows, page) -> list[dict]:
    """How many of ``rows`` each Cairo day of ``page`` has in all, for the headings between the days."""
    days = sorted({timezone.localtime(row.occurred_at).date() for row in page}, reverse=True)
    if not days:
        return []
    spans = {
        f"d{index}": Count("pk", filter=Q(occurred_at__gte=midnight(day), occurred_at__lt=midnight(day + _DAY)))
        for index, day in enumerate(days)
    }
    found = rows.order_by().aggregate(**spans)
    return [{"day": day.isoformat(), "count": found[f"d{index}"]} for index, day in enumerate(days)]


_DAY = timedelta(days=1)


def summary(user, key: str, now: datetime | None = None) -> dict:
    """``totals`` and one row per seller who did something this week or has a follow-up overdue. A lead two sellers were
    in touch with counts once in the total and once for each of them, so the rows can add up to more."""
    now = now or _now()
    today = timezone.localtime(now).date()
    day, week = midnight(today), midnight(week_start(today))
    calls, on_day = Q(kind="call"), Q(occurred_at__gte=day)
    figures = {
        "calls_today": Count("pk", filter=calls & on_day),
        "answered_today": Count("pk", filter=calls & on_day & ~Q(outcome__in=NOT_REACHED)),
        "whatsapp_today": Count("pk", filter=Q(kind="whatsapp") & on_day),
        "meetings_today": Count("pk", filter=Q(kind__in=("meeting", "demo"), outcome="held") & on_day),
        "calls_week": Count("pk", filter=calls),
        "leads_contacted_week": Count("prospect_id", filter=Q(kind__in=CONTACT_KINDS), distinct=True),
    }
    done = ProspectActivity.objects.for_user(user, key).filter(
        kind__in=PEOPLE_KINDS, occurred_at__gte=week, occurred_at__lte=now
    )
    steps = FollowUp.objects.for_user(user, key)
    finished, late = steps.filter(done_at__gte=week), steps.filter(status_filter(OVERDUE, now))
    totals = {
        **done.order_by().aggregate(**figures),
        "followups_done_week": finished.count(),
        "followups_overdue": late.count(),
    }
    people: dict = defaultdict(lambda: dict.fromkeys(FIGURES, 0))
    for row in done.order_by().values("author_id").annotate(**figures):
        people[row.pop("author_id")].update(row)
    for name, rows, whose in (
        ("followups_done_week", finished, "done_by_id"), ("followups_overdue", late, "assignee_id"),
    ):  # fmt: skip
        for row in rows.order_by().values(whose).annotate(n=Count("pk")):
            people[row[whose]][name] = row["n"]
    # guard: unscoped-ok: the names of staff whose actions on leads the caller may see
    names = dict(StaffUser.objects.filter(pk__in=list(people)).values_list("pk", "name"))
    sellers = [{"id": str(pk), "name": names.get(pk, ""), **row} for pk, row in people.items() if pk is not None]
    sellers.sort(key=lambda row: (-row["calls_week"], -row["leads_contacted_week"], row["name"].casefold(), row["id"]))
    return {"today": today.isoformat(), "week_from": week_start(today).isoformat(), "totals": totals,
            "sellers": sellers}  # fmt: skip
