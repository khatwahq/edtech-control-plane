"""The leads and what was done on them, added up in the database for the Reports section (docs/design/reports.md §7, §8;
``reports.sales`` and ``reports.crm_activity``). Read only, on the caller's scoped rows: with ``own`` only the leads
assigned to them. No contact, note or activity text leaves here.

An answer has one row per group (a month, a stage, a seller), never one per lead, but for two: the few leads named in
``Leads.stuck``, and the moves of the leads that were won (``Leads.won_moves``), read as a stream."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from itertools import groupby

from django.db.models import (
    Aggregate,
    Case,
    Count,
    DateTimeField,
    Exists,
    F,
    FilteredRelation,
    FloatField,
    Func,
    IntegerField,
    Max,
    Min,
    OuterRef,
    Q,
    Subquery,
    Sum,
    Value,
    When,
)
from django.db.models.functions import (
    Coalesce,
    Collate,
    ExtractHour,
    ExtractIsoWeekDay,
    Greatest,
    Lower,
    TruncDate,
    TruncMonth,
)
from django.utils import timezone

from .feed import NOT_REACHED, midnight
from .models import CONTACT_KINDS, GRACE, LOST, WON, FollowUp, Prospect, ProspectActivity, Stage

MOVES = ("created", "stage_changed", "lost", "reopened", "converted")
NOT_HELD = ("no_show", "rescheduled", "cancelled")  # of a demo, every result but these was held
ENDED = (WON, LOST)
IS_WON = Q(stage_id=WON)
REACHED = ~Q(outcome__in=NOT_REACHED)  # of a call: every result but these reached the lead
HELD_DEMO = Q(kind="demo") & ~Q(outcome__in=NOT_HELD)


def within(name: str, first: date, last: date) -> Q:
    """The moment ``name`` is on one of the Cairo days ``first``..``last``."""
    return Q(**{f"{name}__gte": midnight(first), f"{name}__lt": midnight(last + timedelta(days=1))})


def _day(moment: datetime | None) -> date | None:
    return None if moment is None else timezone.localtime(moment).date()


class _Seconds(Func):
    """The seconds from the second moment to the first."""

    template = "EXTRACT(EPOCH FROM (%(expressions)s))::float8"
    arg_joiner = " - "
    output_field = FloatField()


class _Days(Func):
    """The whole days from the second moment to the first, as ``timedelta.days``."""

    template = "FLOOR(EXTRACT(EPOCH FROM (%(expressions)s)) / 86400)::int"
    arg_joiner = " - "
    output_field = IntegerField()


class _Median(Aggregate):
    function = "PERCENTILE_CONT"
    template = "%(function)s(0.5) WITHIN GROUP (ORDER BY %(expressions)s)"
    output_field = FloatField()


class _Limit(Func):
    """The moment a follow-up becomes late, the CRM's own rule: the end of its Cairo day, or ``GRACE`` after its time.
    An hour that comes twice, when summer time ends, is the first of the two, as in Python: PostgreSQL alone takes the
    second."""

    template = (
        "LEAST({wall} AT TIME ZONE '%(zone)s',"
        " ({wall} - INTERVAL '1 hour') AT TIME ZONE '%(zone)s' + INTERVAL '1 hour')"
    ).format(wall="COALESCE(%(due_on)s + %(due_time)s + INTERVAL '%(grace)s minutes', (%(due_on)s + 1)::timestamp)")
    output_field = DateTimeField()

    def __init__(self):
        super().__init__(F("due_on"), F("due_time"))

    def as_sql(self, compiler, connection, **extra):
        due_on, due_time = (compiler.compile(source)[0] for source in self.get_source_expressions())
        sql = self.template % {
            "due_on": due_on,
            "due_time": due_time,
            "grace": int(GRACE.total_seconds() // 60),
            "zone": timezone.get_default_timezone_name(),
        }
        return sql, []


@dataclass(frozen=True)
class Move:
    at: datetime
    from_stage: str
    to_stage: str


@dataclass(frozen=True)
class Won:
    """A lead that was won, with its moves, the oldest first."""

    source: str | None
    created_at: datetime
    converted_at: datetime | None
    won: bool  # and still is
    moves: list[Move] = field(default_factory=list)


@dataclass(frozen=True)
class Worth:
    """What the sellers expect of ``count`` leads in one currency; ``known`` of them have an estimate."""

    currency: str
    count: int
    known: int
    amount: int  # minor units


WORTH = {"count": Count("pk"), "known": Count("estimate_minor"), "amount": Sum("estimate_minor")}


def _worth(row: dict) -> Worth:
    return Worth(row["estimate_currency"], row["count"], row["known"], int(row["amount"] or 0))


class Leads:
    """``stages``: the slugs of the open stages in their order."""

    def __init__(self, user, key: str, stages: list[str]):
        self.rows = Prospect.objects.for_user(user, key).order_by()
        self.stages = stages

    def first_day(self) -> date | None:
        # guard: unscoped-ok: the caller's rows, narrowed by for_user in __init__
        return _day(self.rows.aggregate(at=Min("created_at"))["at"])

    def counts(self, **conditions: Q) -> dict[str, int]:
        """How many leads meet each condition."""
        # guard: unscoped-ok: the caller's rows, narrowed by for_user in __init__
        return self.rows.aggregate(**{name: Count("pk", filter=condition) for name, condition in conditions.items()})

    def _place(self, name: str) -> Case:
        """The stage's place in the pipeline; ``NULL`` for one that is not an open stage."""
        whens = [When(**{name: slug}, then=Value(n)) for n, slug in enumerate(self.stages)]
        return Case(*whens, default=None, output_field=IntegerField())

    def _reached(self, rows):
        """``rows`` with ``place``: the furthest open stage each was ever in; a won lead passed them all."""
        # guard: unscoped-ok: a correlated subquery over the activities of leads already narrowed by for_user
        moves = ProspectActivity.objects.filter(prospect=OuterRef("pk"), kind__in=MOVES).order_by().values("prospect")
        furthest = moves.annotate(top=Max(Greatest(self._place("from_stage"), self._place("to_stage")))).values("top")
        return rows.annotate(
            place=Case(
                When(IS_WON, then=Value(len(self.stages))),
                default=Coalesce(Greatest(self._place("stage_id"), Subquery(furthest)), 0),
                output_field=IntegerField(),
            )
        )

    def places(self, which: Q) -> list[tuple[int, int, int]]:
        """``(place, leads, won)`` for each place that leads of ``which`` got to."""
        rows = self._reached(self.rows.filter(which)).values("place")
        return list(rows.annotate(n=Count("pk"), won=Count("pk", filter=IS_WON)).values_list("place", "n", "won"))

    def ended_places(self) -> list[tuple[int, int, int]]:
        return self.places(Q(stage_id__in=ENDED))

    def stages_of(self, which: Q) -> set[str]:
        return set(self.rows.filter(which).values_list("stage_id", flat=True).distinct())

    def by_month_and_source(self, first: date, last: date) -> list[tuple[date, str | None, int]]:
        rows = self.rows.filter(within("created_at", first, last)).annotate(month=TruncMonth("created_at"))
        found = rows.values("month", "source_id").annotate(n=Count("pk")).values_list("month", "source_id", "n")
        return [(_day(month), source, n) for month, source, n in found]

    def open_worth(self) -> dict[str, list[Worth]]:
        """The open leads by stage."""
        # guard: unscoped-ok: the caller's rows, narrowed by for_user in __init__
        rows = self.rows.exclude(stage_id__in=ENDED).values("stage_id", "estimate_currency").annotate(**WORTH)
        found: dict[str, list[Worth]] = {}
        for row in rows:
            found.setdefault(row["stage_id"], []).append(_worth(row))
        return found

    def stuck(self, now: datetime, days: int, limit: int) -> tuple[list[Worth], list[dict]]:
        """The open leads that have been in their stage for more than ``days`` days: what they are worth, and the first
        ``limit`` of them, the longest first."""
        # guard: unscoped-ok: a correlated subquery over the activities of leads already narrowed by for_user
        moves = ProspectActivity.objects.filter(prospect=OuterRef("pk"), kind__in=MOVES).order_by().values("prospect")
        since = Coalesce(Subquery(moves.annotate(at=Max("occurred_at")).values("at")), F("created_at"))
        # guard: unscoped-ok: the caller's rows, narrowed by for_user in __init__
        rows = self.rows.exclude(stage_id__in=ENDED).annotate(since=since)
        rows = rows.filter(since__lte=now - timedelta(days=days + 1))
        named = rows.annotate(days=_Days(Value(now, output_field=DateTimeField()), F("since")))
        named = named.order_by("-days", Collate(Lower("name"), "C"), "created_at", "pk")
        fields = (
            "pk", "name", "brand_name", "stage_id", "days", "estimate_minor", "estimate_currency", "assignee__name",
        )  # fmt: skip
        worth = [_worth(row) for row in rows.values("estimate_currency").annotate(**WORTH)]
        return worth, list(named.values(*fields)[:limit])

    def lost(self, first: date, last: date) -> list[tuple[str, str, int]]:
        """``(reason, the stage it was lost from, leads)`` of the leads lost on the days given."""
        # guard: unscoped-ok: a correlated subquery over the activities of leads already narrowed by for_user
        moves = ProspectActivity.objects.filter(prospect=OuterRef("pk"), kind__in=MOVES, to_stage=LOST)
        left = moves.order_by("-occurred_at", "-created_at", "-id").values("from_stage")[:1]
        rows = self.rows.filter(within("lost_at", first, last)).annotate(left=Coalesce(Subquery(left), Value("")))
        return list(
            rows.values("lost_reason_id", "left").annotate(n=Count("pk")).values_list(*("lost_reason_id", "left", "n"))
        )

    def groups(self, which: Q, name: str) -> list[tuple[str | None, int, int]]:
        """``(value, leads, won)`` for each value of the field ``name``."""
        rows = self.rows.filter(which).values(name).annotate(n=Count("pk"), won=Count("pk", filter=IS_WON))
        return list(rows.values_list(name, "n", "won"))

    def sources(self, which: Q) -> list[tuple[str | None, int, int, int]]:
        """``(source, leads, won, leads a demo was planned or logged for, whatever came of it)``."""
        # guard: unscoped-ok: correlated subqueries over the rows of leads already narrowed by for_user
        planned = Exists(FollowUp.objects.filter(prospect=OuterRef("pk"), kind="demo", cancelled_at__isnull=True))
        # guard: unscoped-ok: as above
        # guard: unscoped-ok: the caller's rows, narrowed by for_user in __init__
        logged = Exists(ProspectActivity.objects.filter(prospect=OuterRef("pk"), kind="demo"))
        rows = self.rows.filter(which).annotate(demo=Case(When(planned | logged, then=Value(1)))).values("source_id")
        rows = rows.annotate(n=Count("pk"), won=Count("pk", filter=IS_WON), demos=Count("demo"))
        return list(rows.values_list("source_id", "n", "won", "demos"))

    def won_clients(self, which: Q) -> list[tuple[str | None, object]]:
        """``(source, the client it became)`` of the leads that are won."""
        return list(self.rows.filter(which, IS_WON).values_list("source_id", "converted_client_id"))

    def won_moves(self, which: Q) -> Iterator[Won]:
        """The leads of ``which`` with their moves, one at a time in the order they came in."""
        rows = self.rows.filter(which).annotate(
            move=FilteredRelation("activities", condition=Q(activities__kind__in=MOVES))
        )
        rows = rows.order_by("created_at", "pk", "move__occurred_at", "move__created_at", "move__pk").values_list(
            "pk", "source_id", "created_at", "converted_at", "stage_id",
            "move__occurred_at", "move__from_stage", "move__to_stage",
        )  # fmt: skip
        for _, held in groupby(rows.iterator(chunk_size=2_000), key=lambda row: row[0]):
            held = list(held)
            _, source, created_at, converted_at, stage, *_ = held[0]
            moves = [Move(*row[5:]) for row in held if row[5] is not None]
            yield Won(source, created_at, converted_at, stage == WON, moves)


@dataclass(frozen=True)
class Seller:
    id: object
    name: str


class Contacts:
    """What people did on the leads: every call, WhatsApp, meeting and demo that was logged, and the follow-ups that
    were not cancelled."""

    def __init__(self, user, key: str):
        self.rows = ProspectActivity.objects.for_user(user, key).filter(kind__in=CONTACT_KINDS).order_by()
        self.leads = Prospect.objects.for_user(user, key).order_by()
        self.steps = FollowUp.objects.for_user(user, key).filter(cancelled_at__isnull=True).order_by()

    def first_day(self) -> date | None:
        # guard: unscoped-ok: the caller's rows, narrowed by for_user in __init__
        return _day(self.rows.aggregate(at=Min("occurred_at"))["at"])

    def calls(self, first: date, last: date) -> tuple[int, int]:
        """``(calls, those that reached the lead)``."""
        rows = self.rows.filter(within("occurred_at", first, last), kind="call")
        found = rows.aggregate(n=Count("pk"), reached=Count("pk", filter=REACHED))
        return found["n"], found["reached"]

    def outcomes(self, first: date, last: date) -> list[tuple[str, int]]:
        rows = self.rows.filter(within("occurred_at", first, last), kind="call").values("outcome")
        return list(rows.annotate(n=Count("pk")).values_list("outcome", "n"))

    def by_day_and_kind(self, first: date, last: date) -> list[tuple[date, str, int]]:
        rows = self.rows.filter(within("occurred_at", first, last)).annotate(on=TruncDate("occurred_at"))
        return list(rows.values("on", "kind").annotate(n=Count("pk")).values_list("on", "kind", "n"))

    def call_hours(self, first: date, last: date) -> list[tuple[int, int, int, int]]:
        """``(weekday, 0 is Monday; hour in Cairo; calls; those that reached the lead)``."""
        rows = self.rows.filter(within("occurred_at", first, last), kind="call")
        rows = rows.annotate(weekday=ExtractIsoWeekDay("occurred_at"), hour=ExtractHour("occurred_at"))
        rows = rows.values("weekday", "hour").annotate(n=Count("pk"), reached=Count("pk", filter=REACHED))
        return [(day - 1, *rest) for day, *rest in rows.values_list("weekday", "hour", "n", "reached")]

    def _waiting(self, first: date, last: date):
        """The leads that came in on the days given, with ``contacted``, their first contact, and ``wait``, the seconds
        until it. One logged for an earlier time counts as at once."""
        # guard: unscoped-ok: a correlated subquery over the activities of leads already narrowed by for_user
        mine = ProspectActivity.objects.filter(prospect=OuterRef("pk"), kind__in=CONTACT_KINDS).order_by()
        contacted = Subquery(mine.values("prospect").annotate(at=Min("occurred_at")).values("at"))
        rows = self.leads.filter(within("created_at", first, last)).annotate(contacted=contacted)
        wait = Greatest(_Seconds(F("contacted"), F("created_at")), Value(0.0))
        return rows.annotate(wait=Case(When(contacted__isnull=False, then=wait), output_field=FloatField()))

    def first_response(self, first: date, last: date) -> tuple[float | None, int, int]:
        """``(median wait in seconds, leads contacted, leads still waiting)``."""
        found = self._waiting(first, last).aggregate(
            median=_Median("wait"), contacted_n=Count("wait"), every=Count("pk")
        )
        return found["median"], found["contacted_n"], found["every"] - found["contacted_n"]

    def by_wait(self, first: date, last: date, limits: tuple[Q, ...]) -> list[tuple[int, int]]:
        """``(leads, won)`` of the contacted leads whose ``wait`` meets each condition."""
        rows = self._waiting(first, last)
        found = rows.aggregate(
            **{f"n{i}": Count("pk", filter=limit) for i, limit in enumerate(limits)},
            **{f"won{i}": Count("pk", filter=limit & IS_WON) for i, limit in enumerate(limits)},
        )
        return [(found[f"n{i}"], found[f"won{i}"]) for i in range(len(limits))]

    def contacts_before_win(self, first: date, last: date) -> list[tuple[int, int]]:
        """``(contacts logged until it was won, leads)`` of the leads won on the days given."""
        # guard: unscoped-ok: a correlated subquery over the activities of leads already narrowed by for_user
        mine = ProspectActivity.objects.filter(
            prospect=OuterRef("pk"), kind__in=CONTACT_KINDS, occurred_at__lte=OuterRef("converted_at")
        )
        counted = Subquery(mine.order_by().values("prospect").annotate(n=Count("pk")).values("n"))
        rows = self.leads.filter(within("converted_at", first, last)).annotate(before=Coalesce(counted, 0))
        return list(rows.values("before").annotate(n=Count("pk")).values_list("before", "n"))

    def by_author(self, first: date, last: date) -> dict[Seller, dict]:
        """What each person logged. ``shown``: the leads they held a demo for, and ``shown_won``: those won by now."""
        rows = self.rows.filter(within("occurred_at", first, last)).values("author_id", "author__name")
        calls = Q(kind="call")
        found = rows.annotate(
            calls=Count("pk", filter=calls),
            reached=Count("pk", filter=calls & REACHED),
            whatsapp=Count("pk", filter=Q(kind="whatsapp")),
            shown=Count("prospect", filter=HELD_DEMO, distinct=True),
            shown_won=Count("prospect", filter=HELD_DEMO & Q(prospect__stage_id=WON), distinct=True),
        )
        return {Seller(row.pop("author_id"), row.pop("author__name")): row for row in found}

    def won_by_seller(self, first: date, last: date) -> dict[Seller, int]:
        rows = self.leads.filter(within("converted_at", first, last), assignee__isnull=False)
        return _by_assignee(rows, Count("pk"))

    def response_by_seller(self, first: date, last: date) -> dict[Seller, float]:
        """The median wait in seconds of the leads assigned to each."""
        rows = self._waiting(first, last).filter(assignee__isnull=False, contacted__isnull=False)
        return _by_assignee(rows, _Median("wait"))

    def late_by_seller(self, now: datetime) -> dict[Seller, int]:
        # guard: unscoped-ok: the caller's rows, narrowed by for_user in __init__
        rows = self.steps.filter(done_at__isnull=True).annotate(limit=_Limit()).filter(limit__lte=now)
        return _by_assignee(rows, Count("pk"))

    def on_time(self, first: date, last: date, now: datetime) -> dict[date, tuple[int, int]]:
        """``{month: (follow-ups due that are done or late, those done before they were late)}``."""
        # guard: unscoped-ok: the caller's rows, narrowed by for_user in __init__
        rows = self.steps.filter(due_on__range=(first, last)).annotate(limit=_Limit(), month=TruncMonth("due_on"))
        rows = rows.filter(Q(done_at__isnull=False) | Q(limit__lte=now)).values("month")
        found = rows.annotate(n=Count("pk"), good=Count("pk", filter=Q(done_at__lt=F("limit"))))
        return {month: (n, good) for month, n, good in found.values_list("month", "n", "good")}

    def demos(self, first: date, last: date) -> dict[date, tuple[int, int]]:
        """``{month: (leads with a demo planned or logged in it, leads that had it)}``; a lead counts once a month."""
        # guard: unscoped-ok: the caller's rows, narrowed by for_user in __init__
        plans = self.steps.filter(kind="demo").annotate(month=TruncMonth("due_on"))
        planned = plans.filter(due_on__range=(first, last)).values("month").annotate(n=Count("prospect", distinct=True))
        booked = dict(planned.values_list("month", "n"))
        logged = self.rows.filter(within("occurred_at", first, last), kind="demo")
        logged = logged.annotate(month=TruncMonth(TruncDate("occurred_at")))
        too = Exists(plans.filter(prospect=OuterRef("prospect"), month=OuterRef("month")))
        logged = logged.annotate(too=Case(When(too, then=Value(1)), default=Value(0))).values("month")
        found = logged.annotate(
            alone=Count("prospect", filter=Q(too=0), distinct=True),
            held=Count("prospect", filter=HELD_DEMO, distinct=True),
        )
        result = {month: (n, 0) for month, n in booked.items()}
        for month, alone, held in found.values_list("month", "alone", "held"):
            result[month] = (booked.get(month, 0) + alone, held)
        return result


def _by_assignee(rows, figure) -> dict:
    found = rows.values("assignee_id", "assignee__name").annotate(figure=figure)
    return {Seller(pk, name): value for pk, name, value in found.values_list("assignee_id", "assignee__name", "figure")}


def demos_booked(user, key: str, start: datetime, end: datetime) -> int:
    """Leads a demo was planned for between the two moments."""
    rows = FollowUp.objects.for_user(user, key).filter(kind="demo", cancelled_at__isnull=True)
    rows = rows.filter(created_at__gte=start, created_at__lt=end)
    return rows.order_by().values("prospect_id").distinct().count()


def ended(user, key: str, start: datetime, end: datetime) -> dict:
    """How many leads were won, and lost, between the two moments and still are."""
    rows = Prospect.objects.for_user(user, key)
    return {
        "won": rows.filter(converted_at__gte=start, converted_at__lt=end).count(),
        "lost": rows.filter(lost_at__gte=start, lost_at__lt=end).count(),
    }


def names(model) -> dict[str, str]:
    """``{slug: name}`` of a list of the pipeline, in its order, the switched off ones too."""
    # guard: unscoped-ok: reference data without a person in it
    return dict(model.objects.order_by("order", "slug").values_list("slug", "name"))


def open_stages() -> list[Stage]:
    # guard: unscoped-ok: reference data without a person in it
    return list(Stage.objects.filter(kind=Stage.Kind.OPEN).order_by("order", "slug"))
