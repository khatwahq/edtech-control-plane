"""Reports, Sales (docs/design/reports.md §7, Screen 80): the leads the reader may see, from the CRM.

Two sets are never mixed. **Came in**: the leads added in the period, followed to where they are now (the funnel, the
conversion, the sources, packages and subjects). **Ended**: the leads won or lost in the period, whenever they came."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta

from django.utils import timezone

from core.periods import Period, compared_with, last_months, month_of
from crm import services as crm
from crm.models import LOST, PROSPECT_READERS, WON
from finance import services as finance
from rbac import services as rbac

from .money import CURRENCY, Amount, change_bp

SERIES, SERIES_MAX = 6, 24
STUCK_DAYS, STUCK_NAMED = 14, 10
MIN_CLOSED = 10  # won or lost leads that reached a stage, before its chance is worth a number
SUBJECTS = 8
# what the board asks and no lead has a field for
NOT_RECORDED = ("student_count", "source_spend")


def crm_key(user) -> str | None:
    held = rbac.effective_permissions(user)
    return next((key for key in PROSPECT_READERS if key in held), None)


def _now() -> datetime:
    return timezone.now()


def _day(moment: datetime) -> date:
    return timezone.localtime(moment).date()


def _bp(part: int, whole: int) -> int | None:
    return round(part * 10_000 / whole) if whole else None


def _mean(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 1) if values else None


class _Book:
    """The leads with what their moves say."""

    def __init__(self, leads: list, stages: list, names: dict):
        self.leads, self.stages, self.names = leads, stages, names
        self.order = {stage.slug: n for n, stage in enumerate(stages)}

    def reached(self, lead) -> int:
        """The furthest open stage it was ever in, as a place in the pipeline; a won lead passed them all."""
        if lead.won:
            return len(self.stages)
        seen = [lead.stage, *(slug for move in lead.moves for slug in (move.from_stage, move.to_stage))]
        return max((self.order[slug] for slug in seen if slug in self.order), default=0)

    def stays(self, lead) -> dict[str, float]:
        """Days in each open stage until it was won. The time it was lost, before it was reopened, is in none."""
        found: dict[str, float] = defaultdict(float)
        at, stage = lead.created_at, None
        for move in lead.moves:
            stage = move.from_stage or stage
            if stage in self.order:
                found[stage] += max((move.at - at).total_seconds(), 0) / 86_400
            at, stage = max(move.at, at), move.to_stage
        return dict(found)

    def days_to_win(self, lead) -> float:
        return sum(self.stays(lead).values())


def report(user, key: str, period: Period) -> dict:
    now = _now()
    last = min(period.last, _day(now))
    book = _Book(crm.report_leads(user, key), crm.report_stages(), crm.report_names())
    first = period.since(_day(book.leads[0].created_at) if book.leads else None)
    before = compared_with(period)
    months = last_months(first, last, SERIES)[-SERIES_MAX:]

    def within(name: str, span: Period | None, start: date | None = None) -> list | None:
        if span is None:
            return None
        begins = start or span.first
        return [row for row in book.leads if (at := getattr(row, name)) and begins <= _day(at) <= span.last]

    came, won, lost = (within(name, period, first) for name in ("created_at", "converted_at", "lost_at"))
    came_before, won_before = within("created_at", before), within("converted_at", before)
    still_open = [row for row in book.leads if not row.won and not row.lost]
    return {
        "period": period.data(first),
        "compared_with": before.data(before.first) if before else None,
        "scope": rbac.effective_permissions(user)[key],
        "currency": CURRENCY,
        "exponent": finance.exponent(CURRENCY),
        "new": _card(came, came_before),
        "won": _card(won, won_before),
        "conversion": _conversion(came, came_before),
        "open": {"count": len(still_open), **_worth(still_open)},
        "new_by_month": _by_month(book, months, last),
        "funnel": _funnel(book, came),
        "stage_days": _stage_days(book, won),
        "forecast": _forecast(book, still_open),
        "stuck": _stuck(book, still_open, now),
        "lost": _lost(book, lost),
        "packages": _groups(came, lambda row: row.package),
        "subjects": _subjects(came),
        "sources": _sources(user, key, book, came),
        "not_recorded": list(NOT_RECORDED),
    }


def _card(now: list, then: list | None) -> dict:
    previous = None if then is None else len(then)
    return {"count": len(now), "previous": previous, "change_bp": change_bp(len(now), previous)}


def _conversion(came: list, before: list | None) -> dict:
    """Of the leads that came in, how many are won **by now**. The newest had less time to be won than the older."""
    won = sum(row.won for row in came)
    return {
        "won": won,
        "of": len(came),
        "bp": _bp(won, len(came)),
        "previous_bp": _bp(sum(row.won for row in before), len(before)) if before is not None else None,
    }


def _worth(leads: list) -> dict:
    """What the sellers expect, in EGP. Another currency stands beside it: a lead has no rate, so none is guessed."""
    sums: Counter = Counter()
    for row in leads:
        if row.amount is not None:
            sums[row.currency] += row.amount
    total = sums.pop(CURRENCY, 0)
    others = [
        {"currency": code, "amount_minor": amount, "exponent": finance.exponent(code)}
        for code, amount in sorted(sums.items())
    ]
    return {
        "amount_minor": total,
        "without_rate": others,
        "without_estimate": sum(row.amount is None for row in leads),
    }


def _by_month(book: _Book, months: list[date], last: date) -> list[dict]:
    found: dict = defaultdict(Counter)
    for row in book.leads:
        if months[0] <= (day := _day(row.created_at)) <= last:
            found[month_of(day)][row.source or ""] += 1
    return [
        {
            "month": f"{month:%Y-%m}",
            "count": found[month].total(),
            "by_source": [{"source": slug or None, "count": n} for slug, n in sorted(found[month].items())],
        }
        for month in months
    ]


def _funnel(book: _Book, came: list) -> list[dict]:
    """How many of the leads that came in got to each stage **or past it**, and the share of the step before."""
    reached = [book.reached(row) for row in came]
    steps = [
        (stage.slug, stage.name, sum(place >= n for place in reached))
        for n, stage in enumerate(book.stages)
        if stage.is_active or any(row.stage == stage.slug for row in came)
    ]
    steps.append((WON, book.names["stages"][WON], sum(row.won for row in came)))
    previous = [None, *(count for _, _, count in steps)]
    return [
        {"stage": slug, "name": name, "count": count, "of_previous_bp": None if n is None else _bp(count, n)}
        for (slug, name, count), n in zip(steps, previous, strict=False)
    ]


def _stage_days(book: _Book, won: list) -> dict:
    """How long the leads won in the period stayed in each stage, on average: the parts add up to the whole."""
    stays = [book.stays(row) for row in won]
    return {
        "leads": len(won),
        "days": _mean([sum(row.values()) for row in stays]),
        "stages": [
            {"stage": stage.slug, "name": stage.name, "days": _mean([row.get(stage.slug, 0) for row in stays])}
            for stage in book.stages
            if stage.is_active or any(stage.slug in row for row in stays)
        ],
    }


def _forecast(book: _Book, still_open: list) -> dict:
    """The open leads by stage, and what of their worth to expect. A stage's chance is **measured**: of all leads that
    reached it and have ended, the share that was won. With fewer than ``MIN_CLOSED`` of them it is ``None``."""
    closed = [(book.reached(row), row.won) for row in book.leads if row.won or row.lost]
    rows, expected, known = [], 0, True
    for n, stage in enumerate(book.stages):
        held = [row for row in still_open if row.stage == stage.slug]
        if not stage.is_active and not held:
            continue
        ends = [won for place, won in closed if place >= n]
        chance = _bp(sum(ends), len(ends)) if len(ends) >= MIN_CLOSED else None
        worth = _worth(held)
        part = None if chance is None else round(worth["amount_minor"] * chance / 10_000)
        if part is not None:
            expected += part
        elif worth["amount_minor"]:
            known = False
        rows.append(
            {
                "stage": stage.slug,
                "name": stage.name,
                "count": len(held),
                **worth,
                "chance_bp": chance,
                "closed": len(ends),
                "expected_minor": part,
            }
        )
    return {"expected_minor": expected if known else None, "min_closed": MIN_CLOSED, "stages": rows}


def _stuck(book: _Book, still_open: list, now: datetime) -> dict:
    """The open leads that have been in their stage for more than ``STUCK_DAYS`` days, the longest first."""
    rows = []
    for row in still_open:
        since = max([move.at for move in row.moves], default=row.created_at)
        if (days := (now - since).days) > STUCK_DAYS:
            rows.append((days, row))
    rows.sort(key=lambda item: (-item[0], item[1].name.casefold()))
    names = book.names["stages"]
    return {
        "after_days": STUCK_DAYS,
        "count": len(rows),
        **_worth([row for _, row in rows]),
        "rows": [
            {
                "id": str(row.id),
                "name": row.name,
                "brand_name": row.brand_name,
                "stage": {"slug": row.stage, "name": names[row.stage]},
                "days": days,
                "amount_minor": row.amount,
                "currency": row.currency or None,
                "assignee": row.assignee,
            }
            for days, row in rows[:STUCK_NAMED]
        ],
    }


def _lost(book: _Book, lost: list) -> dict:
    """Why, and from which stage, the most common reason first."""
    names, counts = book.names["lost_reasons"], defaultdict(Counter)
    for row in lost:
        left = [move.from_stage for move in row.moves if move.to_stage == LOST]
        counts[row.lost_reason][left[-1] if left else ""] += 1
    rows = [
        {
            "reason": slug,
            "name": names[slug],
            "count": found.total(),
            "share_bp": _bp(found.total(), len(lost)),
            "from_stages": [
                {"stage": stage or None, "count": n}
                for stage, n in sorted(found.items(), key=lambda item: book.order.get(item[0], -1))
            ],
        }
        for slug, found in counts.items()
    ]
    return {"count": len(lost), "reasons": sorted(rows, key=lambda row: (-row["count"], row["name"].casefold()))}


def _groups(came: list, name_of) -> list[dict]:
    """The leads that came in by a value of theirs, and how many were won; ``None``: nobody said."""
    found: dict = defaultdict(list)
    for row in came:
        found[name_of(row) or None].append(row)
    rows = [
        {
            "name": name,
            "count": len(held),
            "share_bp": _bp(len(held), len(came)),
            "won": sum(row.won for row in held),
            "won_bp": _bp(sum(row.won for row in held), len(held)),
        }
        for name, held in found.items()
    ]
    return sorted(rows, key=lambda row: (row["name"] is None, -row["count"], (row["name"] or "").casefold()))


def _subjects(came: list) -> dict:
    """The subject is free text: two spellings are one only when they differ in capitals or spaces, and the one written
    most often is shown."""
    spelled = Counter(" ".join(row.subject.split()) for row in came)
    shown: dict[str, str] = {}
    for text in sorted(spelled, key=lambda text: (-spelled[text], text)):
        shown.setdefault(text.casefold(), text)

    def name_of(row) -> str:
        return shown[" ".join(row.subject.split()).casefold()]

    rows = _groups(came, name_of)
    named = [row for row in rows if row["name"] is not None]
    kept = named[:SUBJECTS]
    others = named[SUBJECTS:]
    count, won = sum(row["count"] for row in others), sum(row["won"] for row in others)
    return {
        "rows": kept + [row for row in rows if row["name"] is None],
        "others": {"subjects": len(others), "count": count, "won": won, "won_bp": _bp(won, count)},
    }


def _sources(user, key: str, book: _Book, came: list) -> dict:
    """Each source's leads that came in, how they went, and what the clients they became have paid **so far**: only for
    a reader of the revenue, else ``collected`` is hidden."""
    demos, paid = crm.leads_with_a_demo(user, key), _paid(user)
    names = book.names["sources"]
    found: dict = defaultdict(list)
    for row in came:
        found[row.source].append(row)

    def figures(held: list) -> dict:
        won = [row for row in held if row.won]
        money = (
            None if paid is None else Amount(payment for row in won for payment in paid.get(row.client_id, ())).data()
        )
        return {
            "count": len(held),
            "demos": sum(row.id in demos for row in held),
            "won": len(won),
            "won_bp": _bp(len(won), len(held)),
            "days_to_win": _mean([book.days_to_win(row) for row in won]),
            "collected_minor": money and money["amount_minor"],
            "without_rate": money and money["without_rate"],
        }

    rows = [{"source": slug, "name": names.get(slug), **figures(held)} for slug, held in found.items()]
    rows.sort(key=lambda row: (row["source"] is None, -row["count"], row["name"] or ""))
    return {"collected": {"hidden": paid is None}, "rows": rows, "total": figures(came)}


def _paid(user) -> dict | None:
    """``{client id: what was collected from it, ever}``; ``None`` when the caller may not see it."""
    held = rbac.effective_permissions(user)
    if any(held.get(name) != "all" for name in ("finance.revenue", "clients.business_metrics")):
        return None
    found: dict = defaultdict(list)
    if (first := finance.first_money_day(user)) is not None:
        for row in finance.money_in_egp(user, first, finance.cairo_today()):
            found[row.client_id].append(row)
    return dict(found)


def week(user, first: date, last: date) -> dict:
    """For the Overview: demos booked, leads won and lost on the days given."""
    held = rbac.effective_permissions(user)
    if (key := crm_key(user)) is None or held[key] != "all":
        return {"hidden": True}
    start, end = (timezone.make_aware(datetime.combine(day, time.min)) for day in (first, last + timedelta(days=1)))
    return {"hidden": False, **crm.report_week(user, key, start, end)}
