"""The inbox: one list per person, over the alerts they may see (docs/DATA_MODEL.md, "The inbox as built").

**What is in it.** Nothing is copied to a person. The list is ``services.visible_alerts``, the alerts their permissions
show them at the moment of reading, joined with their own ``InboxState`` rows. So a permission that is taken away hides
the item and lowers the count at once, a new one shows what is open now, and a text or a name is never stale.

**The state of an item**, for one person:

- ``unread``: the alert is open and they have not marked its present ``revision``;
- ``read``: they have, or the alert has cleared (nothing is asked of them any more), or it was raised before their
  account was activated: a new colleague starts with an empty count, and still finds every open item in the list;
- ``done``: they put it away. It leaves their list and their counts; ``restore`` brings it back, read.

**News** (``services.tell``: a piece of work finished well) is an item like the others until the person puts it away.
Nothing ever clears it, so after ``NEWS_KEPT`` it leaves the list and the counts by itself, as a cleared alert does.

**When the alert changes.** An escalation starts a new ``revision``: whatever anyone had marked is void, the item is
unread again and back in the list if it was done. Seen again at the same severity: nothing changes. Cleared: the item
leaves the list and the counts for everybody (``state=cleared`` lists them). Raised again after that: a new alert, so a
new, unread item. An acknowledgement changes nobody's inbox, and a mark here changes nothing on the alert.

**Marks name the revision they were made on.** An alert that escalated meanwhile is refused (409 ``stale_version``, with
the item as it is now) and stays unread: nobody marks what they have not seen. "Mark all" takes the
items the list showed, each with its revision, for the same reason. Never a time: an alert is stamped when it is written
and seen when its transaction commits, which can be after the list was read. A mark repeated, or made twice at once, is
the same as made once.

A mark is personal: no permission beyond seeing the item, no step-up, and no audit event (it changes no record of the
business, and one event per item read would bury the chain).

**Another producer.** An item says its ``source`` (``alert``, or ``message`` for news: both are rows of ``Alert``).
Items of another kind would join here, with their own column on ``InboxState`` beside ``alert``; none is built.

Lock order (docs/DEVELOPMENT.md, step 2g): the person's ``InboxState`` rows by ascending alert id, and nothing else.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from django.db import transaction
from django.db.models import Case, CharField, Count, DateTimeField, F, FilteredRelation, Q, Value, When
from django.db.models.functions import Coalesce
from django.utils import timezone

from core.querysets import SELF
from rbac import services as rbac

from . import details, services
from .categories import CATEGORIES, category_of, in_category
from .exceptions import NotFound, StaleVersion, VersionRequired
from .models import Alert, InboxState

UNREAD, READ, DONE = "unread", "read", "done"
NEWS_KEPT = timedelta(days=30)
# The lists. ``active`` (the default, and what the tabs count): current and not done.
FILTERS = ("active", "unread", "read", "done", "cleared")


def _current(now: datetime) -> Q:
    """What the list still asks attention for: an open alert, or news of the last ``NEWS_KEPT``."""
    return Q(resolved_at__isnull=True) | Q(message=True, resolved_at__gte=now - NEWS_KEPT)


def _in(state: str) -> Q:
    current = _current(timezone.now())
    return {
        "active": current & ~Q(inbox_state=DONE),
        "unread": Q(inbox_state=UNREAD),
        "read": current & Q(inbox_state=READ),
        "done": Q(inbox_state=DONE),
        "cleared": ~current,
    }[state]


def items(user, held=None):
    """The alerts ``user`` may see now, each with ``raised_at``, their own state (``inbox_state``) and its times."""
    held = rbac.effective_permissions(user) if held is None else held
    rows = services.visible_alerts(user, services.reader_key(user, held), held, messages=True)
    marked = Q(mine__revision__gte=F("revision"))  # a mark of an earlier revision counts for nothing
    return rows.annotate(
        raised_at=Coalesce("escalated_at", "opened_at"),
        mine=FilteredRelation("inbox_states", condition=Q(inbox_states__user=user.pk)),
    ).annotate(
        inbox_state=Case(
            When(marked & Q(mine__done_at__isnull=False), then=Value(DONE)),
            When(marked | ~_current(timezone.now()), then=Value(READ)),
            When(raised_at__lt=user.activated_at or timezone.now(), then=Value(READ)),
            default=Value(UNREAD),
            output_field=CharField(),
        ),
        read_at=Case(When(marked, then=F("mine__read_at")), output_field=DateTimeField()),
        done_at=Case(When(marked, then=F("mine__done_at")), output_field=DateTimeField()),
    )


def listed(user, held, state: str, category: str | None):
    rows = items(user, held).filter(_in(state))
    if category is not None:
        rows = rows.filter(in_category(category))
    return rows.order_by("-resolved_at", "-id") if state == "cleared" else rows.order_by("-raised_at", "-id")


def counts(user, held=None) -> dict:
    """``{"unread": n, "tabs": {"all" and each category: {"total", "unread"}}}`` of the ``active`` list. One query over
    the current items only (few, whatever the history), however many the person has read."""
    tabs = {name: {"total": 0, "unread": 0} for name in ("all", *CATEGORIES)}
    rows = items(user, held).filter(_in("active")).order_by().values("kind")
    for kind, total, unread in rows.annotate(
        total=Count("pk"), unread=Count("pk", filter=Q(inbox_state=UNREAD))
    ).values_list("kind", "total", "unread"):
        for tab in (tabs["all"], tabs[category_of(kind)]):
            tab["total"] += total
            tab["unread"] += unread
    return {"unread": tabs["all"]["unread"], "tabs": tabs}


def data(user, held, alerts) -> list[dict]:
    """A page of ``items`` for the API. The number of queries does not depend on the number of items."""
    alerts = list(alerts)
    news_from = timezone.now() - NEWS_KEPT
    typed = details.of(user, held, alerts)
    return [
        {
            "id": str(alert.pk),
            "source": "message" if alert.message else "alert",
            "category": category_of(alert.kind),
            "kind": alert.kind,
            "severity": alert.severity,
            "state": alert.inbox_state,
            "revision": alert.revision,
            "read_at": alert.read_at,
            "done_at": alert.done_at,
            "raised_at": alert.raised_at,
            "cleared_at": None if alert.message and alert.resolved_at >= news_from else alert.resolved_at,
            "acknowledged_at": alert.acknowledged_at,
            "text": alert.text,
            "link": alert.link,
            "subject_type": alert.subject_type,
            "subject_id": str(alert.subject_id) if alert.subject_id else None,
            "subject_name": details.subject_name(alert, typed[alert.pk]),
            **typed[alert.pk],
        }
        for alert in alerts
    ]


# --- marking --------------------------------------------------------------------------------------------------------


def _seen(user, alert_id, revision: int | None) -> Alert:
    """The item as the person may see it now, at the revision they name."""
    alert = items(user).filter(pk=alert_id).first()
    if alert is None:
        raise NotFound("This item is not in your inbox.", "not_found")
    if revision is None:
        raise VersionRequired("Name the revision this mark was made on.", "version_required")
    if revision != alert.revision:
        raise StaleVersion
    return alert


def _mark(user, marks: dict, now: datetime) -> None:
    """Marks each alert of ``{alert id: revision}`` read, once. A mark already there at that revision or a later one
    stays as it is; one of an earlier revision starts afresh. The caller holds the transaction."""
    ids = sorted(marks)
    # guard: unscoped-ok: the person's own rows, for alerts just found in their inbox
    InboxState.objects.bulk_create(
        [InboxState(user=user, alert_id=pk, revision=marks[pk], read_at=now) for pk in ids],
        ignore_conflicts=True,  # marked before, or by another request at this moment: its row is locked and read next
    )
    mine = InboxState.objects.for_user(user, SELF)
    rows = list(mine.select_for_update(of=("self",)).filter(alert_id__in=ids).order_by("alert_id"))
    stale = [row for row in rows if row.revision < marks[row.alert_id]]
    for row in stale:
        row.revision, row.read_at, row.done_at = marks[row.alert_id], now, None
        row.updated_at = now
    # guard: unscoped-ok: the person's own rows, locked above
    InboxState.objects.bulk_update(stale, ["revision", "read_at", "done_at", "updated_at"])


@transaction.atomic
def mark_read(user, alert_id, *, revision: int | None) -> None:
    alert = _seen(user, alert_id, revision)
    _mark(user, {alert.pk: alert.revision}, timezone.now())


@transaction.atomic
def mark_done(user, alert_id, *, revision: int | None) -> None:
    alert = _seen(user, alert_id, revision)
    now = timezone.now()
    _mark(user, {alert.pk: alert.revision}, now)
    mine = InboxState.objects.for_user(user, SELF).filter(alert_id=alert.pk, revision=alert.revision)
    mine.filter(done_at__isnull=True).update(done_at=now, updated_at=now)


@transaction.atomic
def restore(user, alert_id, *, revision: int | None) -> None:
    """Undoes ``mark_done``: the item is back in the list, read."""
    alert = _seen(user, alert_id, revision)
    mine = InboxState.objects.for_user(user, SELF).filter(alert_id=alert.pk, revision=alert.revision)
    mine.filter(done_at__isnull=False).update(done_at=None, updated_at=timezone.now())


@transaction.atomic
def mark_all_read(user, shown: list[tuple]) -> int:
    """Marks read the items of ``shown``, ``(alert id, revision)`` as the person's list showed them. One that is not
    unread any more, escalated meanwhile or is not theirs to see now is left as it is. Returns how many were marked."""
    shown = set(shown)
    rows = items(user).filter(_in(UNREAD), pk__in={pk for pk, _revision in shown})
    marks = {pk: revision for pk, revision in rows.values_list("pk", "revision") if (pk, revision) in shown}
    if marks:
        _mark(user, marks, timezone.now())
    return len(marks)
