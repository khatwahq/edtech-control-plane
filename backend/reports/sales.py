"""Reports, Sales (docs/design/reports.md §7, Screen 80): the leads the reader may see, from the CRM.

Two sets are never mixed. **Came in**: the leads added in the period, followed to where they are now (the funnel, the
conversion, the sources, packages and subjects). **Ended**: the leads won or lost in the period, whenever they came.

The leads are added up in the database (``crm.report_rows``): only won ones and the few named are read."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta

from django.db.models import Q
from django.utils import timezone

from core.periods import Period, compared_with, last_months
from crm import services as crm
from crm.models import PROSPECT_READERS, WON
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
    """The CRM reader permission with the widest scope the caller holds, or ``None``."""
    held = rbac.effective_permissions(user)
    return crm.reader_key(user) if any(key in held for key in PROSPECT_READERS) else None


def _now() -> datetime:
    return timezone.now()


def _day(moment: datetime) -> date:
    return timezone.localtime(moment).date()


def _bp(part: int, whole: int) -> int | None:
    return round(part * 10_000 / whole) if whole else None


def _mean(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 1) if values else None


def _stays(lead, slugs: set[str]) -> dict[str, float]:
    """Days in each open stage until it was won. The time it was lost, before it was reopened, is in none."""
    found: dict[str, float] = defaultdict(float)
    at, stage = lead.created_at, None
    for move in lead.moves:
        stage = move.from_stage or stage
        if stage in slugs:
            found[stage] += max((move.at - at).total_seconds(), 0) / 86_400
        at, stage = max(move.at, at), move.to_stage
    return found


def report(user, key: str, period: Period) -> dict:
    now = _now()
    last = min(period.last, _day(now))
    stages, names = crm.report_stages(), crm.report_names()
    leads = crm.report_leads(user, key, [stage.slug for stage in stages])
    first = period.since(leads.first_day() if period.first is None else None)
    before = compared_with(period)
    months = last_months(first, last, SERIES)[-SERIES_MAX:]

    came, won = (crm.report_within(name, first, period.last) for name in ("created_at", "converted_at"))
    is_won = Q(stage_id=WON)
    conditions = {"new": came, "won": won, "new_won": came & is_won}
    if before:
        came_then, won_then = (
            crm.report_within(name, before.first, before.last) for name in ("created_at", "converted_at")
        )
        conditions |= {"new_then": came_then, "won_then": won_then, "new_won_then": came_then & is_won}
    counts = leads.counts(**conditions)
    open_worth = leads.open_worth()
    in_stage, to_win = _won_days(leads, came, won, first, period.last)
    return {
        "period": period.data(first),
        "compared_with": before.data(before.first) if before else None,
        "scope": rbac.effective_permissions(user)[key],
        "currency": CURRENCY,
        "exponent": finance.exponent(CURRENCY),
        "new": _card(counts["new"], counts.get("new_then")),
        "won": _card(counts["won"], counts.get("won_then")),
        # of the leads that came in, how many are won **by now**: the newest had less time to be won than the older
        "conversion": {
            "won": counts["new_won"],
            "of": counts["new"],
            "bp": _bp(counts["new_won"], counts["new"]),
            "previous_bp": _bp(counts["new_won_then"], counts["new_then"]) if before else None,
        },
        "open": _counted_worth([row for held in open_worth.values() for row in held]),
        "new_by_month": _by_month(leads, months, last),
        "funnel": _funnel(leads, came, stages, names["stages"][WON]),
        "stage_days": _stage_days(stages, in_stage),
        "forecast": _forecast(stages, leads.ended_places(), open_worth),
        "stuck": _stuck(leads, names["stages"], now),
        "lost": _lost(leads.lost(first, period.last), stages, names["lost_reasons"]),
        "packages": _groups(leads.groups(came, "package__name"), counts["new"]),
        "subjects": _subjects(leads.groups(came, "subject"), counts["new"]),
        "sources": _sources(user, leads, came, names["sources"], to_win),
        "not_recorded": list(NOT_RECORDED),
    }


def _card(now: int, then: int | None) -> dict:
    return {"count": now, "previous": then, "change_bp": change_bp(now, then)}


def _worth(rows: list) -> dict:
    """What the sellers expect, in EGP. Another currency stands beside it: a lead has no rate, so none is guessed."""
    sums: Counter = Counter()
    for row in rows:
        if row.known:
            sums[row.currency] += row.amount
    total = sums.pop(CURRENCY, 0)
    others = [
        {"currency": code, "amount_minor": amount, "exponent": finance.exponent(code)}
        for code, amount in sorted(sums.items())
    ]
    return {
        "amount_minor": total,
        "without_rate": others,
        "without_estimate": sum(row.count - row.known for row in rows),
    }


def _counted_worth(rows: list) -> dict:
    return {"count": sum(row.count for row in rows), **_worth(rows)}


def _by_month(leads, months: list[date], last: date) -> list[dict]:
    found: dict = defaultdict(Counter)
    for month, source, n in leads.by_month_and_source(months[0], last):
        found[month][source or ""] += n
    return [
        {
            "month": f"{month:%Y-%m}",
            "count": found[month].total(),
            "by_source": [{"source": slug or None, "count": n} for slug, n in sorted(found[month].items())],
        }
        for month in months
    ]


def _funnel(leads, came, stages: list, won_name: str) -> list[dict]:
    """How many of the leads that came in got to each stage **or past it**, and the share of the step before."""
    reached, held = leads.places(came), leads.stages_of(came)
    steps = [
        (stage.slug, stage.name, sum(count for place, count, _ in reached if place >= n))
        for n, stage in enumerate(stages)
        if stage.is_active or stage.slug in held
    ]
    steps.append((WON, won_name, sum(won for _, _, won in reached)))
    previous = [None, *(count for _, _, count in steps)]
    return [
        {"stage": slug, "name": name, "count": count, "of_previous_bp": None if n is None else _bp(count, n)}
        for (slug, name, count), n in zip(steps, previous, strict=False)
    ]


def _won_days(leads, came, won, first: date, last: date) -> tuple[list[dict], list[tuple[str | None, float]]]:
    """The days in each stage of the leads won in the period, and ``(source, days to win)`` of those that came in then
    and are won by now. Only won leads are read, as a stream."""
    slugs, in_stage, to_win = set(leads.stages), [], []
    for lead in leads.won_moves(won | (came & Q(stage_id=WON))):
        days = _stays(lead, slugs)
        if lead.converted_at and first <= _day(lead.converted_at) <= last:
            in_stage.append(days)
        if lead.won and first <= _day(lead.created_at) <= last:
            to_win.append((lead.source, sum(days.values())))
    return in_stage, to_win


def _stage_days(stages: list, stays: list[dict]) -> dict:
    """How long the leads won in the period stayed in each stage, on average: the parts add up to the whole."""
    return {
        "leads": len(stays),
        "days": _mean([sum(row.values()) for row in stays]),
        "stages": [
            {"stage": stage.slug, "name": stage.name, "days": _mean([row.get(stage.slug, 0) for row in stays])}
            for stage in stages
            if stage.is_active or any(stage.slug in row for row in stays)
        ],
    }


def _forecast(stages: list, closed: list[tuple[int, int, int]], open_worth: dict) -> dict:
    """The open leads by stage, and what of their worth to expect. A stage's chance is **measured**: of all leads that
    reached it and have ended, the share that was won. With fewer than ``MIN_CLOSED`` of them it is ``None``."""
    rows, expected, known = [], 0, True
    for n, stage in enumerate(stages):
        held = open_worth.get(stage.slug, [])
        if not stage.is_active and not held:
            continue
        ends = sum(count for place, count, _ in closed if place >= n)
        won = sum(count for place, _, count in closed if place >= n)
        chance = _bp(won, ends) if ends >= MIN_CLOSED else None
        worth = _counted_worth(held)
        part = None if chance is None else round(worth["amount_minor"] * chance / 10_000)
        if part is not None:
            expected += part
        elif worth["amount_minor"]:
            known = False
        rows.append(
            {
                "stage": stage.slug,
                "name": stage.name,
                **worth,
                "chance_bp": chance,
                "closed": ends,
                "expected_minor": part,
            }
        )
    return {"expected_minor": expected if known else None, "min_closed": MIN_CLOSED, "stages": rows}


def _stuck(leads, names: dict, now: datetime) -> dict:
    """The open leads that have been in their stage for more than ``STUCK_DAYS`` days, the longest first."""
    worth, rows = leads.stuck(now, STUCK_DAYS, STUCK_NAMED)
    return {
        "after_days": STUCK_DAYS,
        **_counted_worth(worth),
        "rows": [
            {
                "id": str(row["pk"]),
                "name": row["name"],
                "brand_name": row["brand_name"],
                "stage": {"slug": row["stage_id"], "name": names[row["stage_id"]]},
                "days": row["days"],
                "amount_minor": row["estimate_minor"],
                "currency": row["estimate_currency"] or None,
                "assignee": row["assignee__name"],
            }
            for row in rows
        ],
    }


def _lost(lost: list[tuple[str, str, int]], stages: list, names: dict) -> dict:
    """Why, and from which stage, the most common reason first."""
    order, counts = {stage.slug: n for n, stage in enumerate(stages)}, defaultdict(Counter)
    for reason, left, n in lost:
        counts[reason][left] += n
    total = sum(found.total() for found in counts.values())
    rows = [
        {
            "reason": slug,
            "name": names[slug],
            "count": found.total(),
            "share_bp": _bp(found.total(), total),
            "from_stages": [
                {"stage": stage or None, "count": n}
                for stage, n in sorted(found.items(), key=lambda item: (order.get(item[0], -1), item[0]))
            ],
        }
        for slug, found in counts.items()
    ]
    return {"count": total, "reasons": sorted(rows, key=lambda row: (-row["count"], row["name"].casefold()))}


def _groups(found: list[tuple[str | None, int, int]], came: int) -> list[dict]:
    """The leads that came in by a value of theirs, and how many were won; ``None``: nobody said."""
    sums: dict = defaultdict(lambda: [0, 0])
    for name, count, won in found:
        sums[name or None][0] += count
        sums[name or None][1] += won
    rows = [
        {"name": name, "count": count, "share_bp": _bp(count, came), "won": won, "won_bp": _bp(won, count)}
        for name, (count, won) in sums.items()
    ]
    return sorted(
        rows, key=lambda row: (row["name"] is None, -row["count"], (row["name"] or "").casefold(), row["name"] or "")
    )


def _subjects(found: list[tuple[str, int, int]], came: int) -> dict:
    """The subject is free text: two spellings are one only when they differ in capitals or spaces, and the one written
    most often is shown."""
    spelled: Counter = Counter()
    for text, count, _ in found:
        spelled[" ".join(text.split())] += count
    shown: dict[str, str] = {}
    for text in sorted(spelled, key=lambda text: (-spelled[text], text)):
        shown.setdefault(text.casefold(), text)

    rows = _groups([(shown[" ".join(text.split()).casefold()], count, won) for text, count, won in found], came)
    named = [row for row in rows if row["name"] is not None]
    kept = named[:SUBJECTS]
    others = named[SUBJECTS:]
    count, won = sum(row["count"] for row in others), sum(row["won"] for row in others)
    return {
        "rows": kept + [row for row in rows if row["name"] is None],
        "others": {"subjects": len(others), "count": count, "won": won, "won_bp": _bp(won, count)},
    }


def _sources(user, leads, came, names: dict, to_win: list[tuple[str | None, float]]) -> dict:
    """Each source's leads that came in, how they went, and what the clients they became have paid **so far**: only for
    a reader of the revenue, else ``collected`` is hidden."""
    paid, found = _paid(user), leads.sources(came)
    clients = [] if paid is None else leads.won_clients(came)

    def figures(held: list, days: list[float], ids: list) -> dict:
        count, won, demos = (sum(row[place] for row in held) for place in (1, 2, 3))
        money = None if paid is None else Amount(payment for pk in ids for payment in paid.get(pk, ())).data()
        return {
            "count": count,
            "demos": demos,
            "won": won,
            "won_bp": _bp(won, count),
            "days_to_win": _mean(days),
            "collected_minor": money and money["amount_minor"],
            "without_rate": money and money["without_rate"],
        }

    rows = [
        {
            "source": slug,
            "name": names.get(slug),
            **figures(
                [row],
                [days for source, days in to_win if source == slug],
                [pk for source, pk in clients if source == slug],
            ),
        }
        for row in found
        for slug in (row[0],)
    ]
    rows.sort(key=lambda row: (row["source"] is None, -row["count"], row["name"] or "", row["source"] or ""))
    total = figures(found, [days for _, days in to_win], [pk for _, pk in clients])
    return {"collected": {"hidden": paid is None}, "rows": rows, "total": total}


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
