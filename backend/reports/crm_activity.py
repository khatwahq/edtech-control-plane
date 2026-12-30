"""Reports, CRM activity (docs/design/reports.md §8, Screen 84): what the sellers did and what came of it, on the leads
the reader may see. A **contact** is a logged call, WhatsApp, meeting or demo; a note is none.

Everything is added up in the database (``crm.report_rows``): no lead, contact or follow-up is read one by one."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, datetime, timedelta

from django.db.models import Q
from django.utils import timezone

from core.periods import Period, compared_with, last_months, next_month
from crm import services as crm
from rbac import services as rbac

from .money import change_bp

SERIES, SERIES_MAX = 6, 24
WEEKS = 8
SATURDAY = 5  # date.weekday(): the sellers' week begins on it
MIN_CALLS = 5  # calls of one weekday and hour, before their share is worth a number
SLOT = 2  # hours
HOUR = 3_600  # seconds
SPEEDS = ("under_1h", "1h_to_24h", "over_24h")
CONTACTS = ("0", "1_2", "3_4", "5_6", "7_plus")


def _now() -> datetime:
    return timezone.now()


def _day(moment: datetime) -> date:
    return timezone.localtime(moment).date()


def _bp(part: int, whole: int) -> int | None:
    return round(part * 10_000 / whole) if whole else None


def _minutes(seconds: float | None) -> int | None:
    return None if seconds is None else round(seconds / 60)


def report(user, key: str, period: Period) -> dict:
    now = _now()
    last = min(period.last, _day(now))
    done = crm.report_contacts(user, key)
    first = period.since(done.first_day() if period.first is None else None)
    before = compared_with(period)
    months = last_months(first, last, SERIES)[-SERIES_MAX:]
    ends = next_month(months[-1]) - timedelta(days=1)  # a month is whole here: what is planned later in it counts

    calls, reached = done.calls(first, last)
    calls_then, reached_then = done.calls(before.first, before.last) if before else (None, None)
    median, contacted, waiting = done.first_response(first, last)
    late = done.late_by_seller(now)
    on_time, demos = done.on_time(months[0], ends, now), done.demos(months[0], ends)
    return {
        "period": period.data(first),
        "compared_with": before.data(before.first) if before else None,
        "scope": rbac.effective_permissions(user)[key],
        "calls": {"count": calls, "previous": calls_then, "change_bp": change_bp(calls, calls_then)},
        "answered": {
            "count": reached,
            "bp": _bp(reached, calls),
            "previous_bp": _bp(reached_then, calls_then) if calls_then else None,
        },
        "first_response": {"median_minutes": _minutes(median), "leads": contacted, "not_contacted": waiting},
        "overdue": {"count": sum(late.values())},
        "by_week": _by_week(done, last),
        "by_speed": _by_speed(done, first, last),
        "call_times": _call_times(done.call_hours(first, last)),
        "contacts_to_win": _contacts_to_win(done.contacts_before_win(first, last)),
        "sellers": _sellers(done, late, first, last),
        "on_time": [
            {"month": f"{month:%Y-%m}", "due": due, "on_time": good, "bp": _bp(good, due)}
            for month in months
            for due, good in (on_time.get(month, (0, 0)),)
        ],
        "outcomes": [
            {"outcome": outcome, "count": n, "share_bp": _bp(n, calls)}
            for outcome, n in sorted(done.outcomes(first, last), key=lambda item: (-item[1], item[0]))
        ],
        "demos": [
            {"month": f"{month:%Y-%m}", "booked": booked, "held": held}
            for month in months
            for booked, held in (demos.get(month, (0, 0)),)
        ],
    }


def _by_week(done, last: date) -> list[dict]:
    """The newest 8 weeks up to the period's last day, whatever its length."""
    newest = last - timedelta(days=(last.weekday() - SATURDAY) % 7)
    starts = [newest - timedelta(days=7 * back) for back in reversed(range(WEEKS))]
    kinds: dict = defaultdict(Counter)
    for day, kind, n in done.by_day_and_kind(starts[0], last):
        kinds[day - timedelta(days=(day.weekday() - SATURDAY) % 7)][kind] += n
    return [
        {
            "from": first.isoformat(),
            "calls": kinds[first]["call"],
            "whatsapp": kinds[first]["whatsapp"],
            "meetings": kinds[first]["meeting"] + kinds[first]["demo"],
        }
        for first in starts
    ]


def _by_speed(done, first: date, last: date) -> list[dict]:
    """The leads that came in by how long the first contact took, and how many of them are won by now."""
    limits = (Q(wait__lt=HOUR), Q(wait__gte=HOUR, wait__lte=24 * HOUR), Q(wait__gt=24 * HOUR))
    return [
        {"speed": name, "leads": leads, "won": won, "won_bp": _bp(won, leads)}
        for name, (leads, won) in zip(SPEEDS, done.by_wait(first, last, limits), strict=True)
    ]


def _call_times(hours: list[tuple[int, int, int, int]]) -> dict:
    """The share of calls that reached the lead, by weekday (0 is Monday) and two hours of the Cairo day."""
    found: dict = defaultdict(lambda: [0, 0])
    for weekday, hour, calls, reached in hours:
        slot = found[(weekday, hour - hour % SLOT)]
        slot[0] += calls
        slot[1] += reached
    rows = [
        {
            "weekday": weekday,
            "hour": hour,
            "calls": calls,
            "answered_bp": _bp(reached, calls) if calls >= MIN_CALLS else None,
        }
        for (weekday, hour), (calls, reached) in sorted(found.items())
    ]
    known = [row for row in rows if row["answered_bp"] is not None]
    best = max(known, key=lambda row: (row["answered_bp"], row["calls"]), default=None)
    return {"min_calls": MIN_CALLS, "slot_hours": SLOT, "best": best, "rows": rows}


def _contacts_to_win(won: list[tuple[int, int]]) -> list[dict]:
    """The leads won in the period by the contacts logged before that."""
    counts: Counter = Counter()
    for contacts, leads in won:
        counts[CONTACTS[min((contacts + 1) // 2, 4)]] += leads
    return [{"contacts": name, "won": counts[name]} for name in CONTACTS]


def _sellers(done, late: dict, first: date, last: date) -> list[dict]:
    """What each person logged; the leads won, the first contact and the late follow-ups are those assigned to them."""
    logged, waits = done.by_author(first, last), done.response_by_seller(first, last)
    wins, none = done.won_by_seller(first, last), Counter()
    rows = []
    for seller in {**logged, **waits, **wins, **late}:
        own = logged.get(seller, none)
        rows.append(
            {
                "seller": {"id": str(seller.id), "name": seller.name},
                "calls": own["calls"],
                "answered_bp": _bp(own["reached"], own["calls"]),
                "whatsapp": own["whatsapp"],
                "demos": own["shown"],
                "won": wins.get(seller, 0),
                "won_of_demos_bp": _bp(own["shown_won"], own["shown"]),
                "first_response_minutes": _minutes(waits.get(seller)),
                "overdue": late.get(seller, 0),
            }
        )
    return sorted(rows, key=lambda row: (-row["calls"], row["seller"]["name"].casefold(), row["seller"]["id"]))
