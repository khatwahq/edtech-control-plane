"""Sales Today (docs/design/crm.md §12, Screen 74): the leads to work on now, each once, in three groups.

- ``overdue``: a follow-up of theirs is overdue (``tab_filter``), the most recent day first;
- ``today``: one is due today and none is overdue, by time, those without a time first;
- ``never_contacted``: open leads nobody called, messaged or met, with nothing planned, the oldest first. One with a
  first call planned for Thursday comes up on Thursday.

``done`` counts the leads with a follow-up completed today, or contacted for the first time today, that are in no group
any more. So ``done`` and what is left add up, and a snoozed follow-up is neither. Days are Cairo days."""

from __future__ import annotations

from datetime import datetime, timedelta

from django.db.models import Exists, OuterRef
from django.utils import timezone

from .feed import midnight
from .models import CONTACT_KINDS, LOST, OVERDUE_TAB, TODAY_TAB, WON, FollowUp, ProspectActivity, tab_filter

GROUP_MAX = 100  # rows of a group; its count is of all


def _contact(**when):
    # guard: unscoped-ok: a correlated subquery over the activities of prospects already narrowed by for_user
    return Exists(ProspectActivity.objects.filter(prospect=OuterRef("pk"), kind__in=CONTACT_KINDS, **when))


def groups(steps, leads, now: datetime) -> dict:
    """``steps`` (follow-ups) and ``leads`` (prospects): the caller's, already scoped and narrowed to a person.
    Returns each group as ``[(prospect id, follow-up id or None)]``, how many leads it has in ``counts``, and ``done``.
    Of ``never_contacted``, the leads of a whole import, only the first ``GROUP_MAX`` are read."""
    ordered = steps.order_by(*FollowUp._meta.ordering).values_list("prospect_id", "pk", "due_on")
    late: dict = {}
    for prospect, step, due_on in ordered.filter(tab_filter(OVERDUE_TAB, now)):
        late.setdefault(prospect, (due_on, step))  # the oldest one of a lead
    due: dict = {}
    for prospect, step, _ in ordered.filter(tab_filter(TODAY_TAB, now)):
        if prospect not in late:
            due.setdefault(prospect, step)
    # guard: unscoped-ok: a correlated subquery over the follow-ups of prospects already narrowed by for_user
    planned = Exists(FollowUp.objects.filter(prospect=OuterRef("pk")).open())
    fresh = leads.exclude(stage_id__in=[WON, LOST]).filter(~_contact(), ~planned).order_by("created_at", "pk")
    never = list(fresh.values_list("pk", flat=True)[:GROUP_MAX])
    start = midnight(timezone.localtime(now).date())
    done = set(steps.filter(done_at__gte=start).order_by().values_list("prospect_id", flat=True))
    first = leads.filter(_contact(occurred_at__gte=start), ~_contact(occurred_at__lt=start))
    done |= set(first.order_by().values_list("pk", flat=True))
    done -= late.keys() | due.keys()
    done -= set(fresh.filter(pk__in=done).order_by().values_list("pk", flat=True))
    return {
        "counts": {"overdue": len(late), "today": len(due), "never_contacted": fresh.count()},
        "overdue": [(lead, step) for lead, (_, step) in sorted(late.items(), key=lambda row: row[1][0], reverse=True)],
        "today": list(due.items()),
        "never_contacted": [(lead, None) for lead in never],
        "done": len(done),
    }


def tomorrow(steps, now: datetime):
    day = timezone.localtime(now).date() + timedelta(days=1)
    return steps.open().filter(due_on=day).order_by(*FollowUp._meta.ordering)
