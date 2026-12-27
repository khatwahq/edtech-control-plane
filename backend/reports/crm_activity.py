"""Reports, CRM activity (docs/design/reports.md §8, Screen 84): what the sellers did and what came of it, on the leads
the reader may see. A **contact** is a logged call, WhatsApp, meeting or demo; a note is none."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, datetime, time, timedelta
from statistics import median

from django.utils import timezone

from core.periods import Period, compared_with, last_months, month_of
from crm import services as crm
from crm.models import GRACE
from rbac import services as rbac

from .money import change_bp

SERIES, SERIES_MAX = 6, 24
WEEKS = 8
SATURDAY = 5  # date.weekday(): the sellers' week begins on it
MIN_CALLS = 5  # calls of one weekday and hour, before their share is worth a number
SLOT = 2  # hours
# every result of a call but these reached the lead; of a demo, every result but these was held
NOT_REACHED = ("no_answer", "busy", "wrong_number")
NOT_HELD = ("no_show", "rescheduled", "cancelled")
SPEEDS = ("under_1h", "1h_to_24h", "over_24h")
CONTACTS = ("0", "1_2", "3_4", "5_6", "7_plus")


def _now() -> datetime:
    return timezone.now()


def _day(moment: datetime) -> date:
    return timezone.localtime(moment).date()


def _bp(part: int, whole: int) -> int | None:
    return round(part * 10_000 / whole) if whole else None


def _reached(call) -> bool:
    return call.outcome not in NOT_REACHED


def _held(demo) -> bool:
    return demo.outcome not in NOT_HELD


def _within(rows, first: date, last: date) -> list:
    return [row for row in rows if first <= _day(row.at) <= last]


def report(user, key: str, period: Period) -> dict:
    now = _now()
    last = min(period.last, _day(now))
    contacts, leads = crm.report_contacts(user, key), crm.report_leads(user, key)
    followups = crm.report_followups(user, key)
    first = period.since(min((_day(row.at) for row in contacts), default=None))
    before = compared_with(period)
    months = last_months(first, last, SERIES)[-SERIES_MAX:]
    by_lead = defaultdict(list)
    for row in contacts:
        by_lead[row.lead].append(row)

    done = _within(contacts, first, last)
    calls = [row for row in done if row.kind == "call"]
    then = [row for row in _within(contacts, before.first, before.last) if row.kind == "call"] if before else None
    came = [row for row in leads if first <= _day(row.created_at) <= last]
    waits = {row.id: _wait(row, by_lead[row.id]) for row in came}
    won = [row for row in leads if row.converted_at and first <= _day(row.converted_at) <= last]
    late = [row for row in followups if row.open and _limit(row) <= now]
    return {
        "period": period.data(first),
        "compared_with": before.data(before.first) if before else None,
        "scope": rbac.effective_permissions(user)[key],
        "calls": {
            "count": len(calls),
            "previous": None if then is None else len(then),
            "change_bp": change_bp(len(calls), None if then is None else len(then)),
        },
        "answered": {
            "count": sum(map(_reached, calls)),
            "bp": _bp(sum(map(_reached, calls)), len(calls)),
            "previous_bp": _bp(sum(map(_reached, then)), len(then)) if then else None,
        },
        "first_response": {
            "median_minutes": _median(waits.values()),
            "leads": sum(wait is not None for wait in waits.values()),
            "not_contacted": sum(wait is None for wait in waits.values()),
        },
        "overdue": {"count": len(late)},
        "by_week": _by_week(contacts, last),
        "by_speed": _by_speed(came, waits),
        "call_times": _call_times(calls),
        "contacts_to_win": _contacts_to_win(won, by_lead),
        "sellers": _sellers(done, came, waits, won, late, leads),
        "on_time": [_on_time(followups, month, now) for month in months],
        "outcomes": [
            {"outcome": outcome, "count": n, "share_bp": _bp(n, len(calls))}
            for outcome, n in sorted(
                Counter(row.outcome for row in calls).items(), key=lambda item: (-item[1], item[0])
            )
        ],
        "demos": [_demos(contacts, followups, month) for month in months],
    }


def _wait(lead, contacts: list) -> float | None:
    """Minutes from the lead's coming in to its first contact; one logged for an earlier time counts as at once."""
    if not contacts:
        return None
    return max((min(row.at for row in contacts) - lead.created_at).total_seconds() / 60, 0)


def _median(values) -> int | None:
    known = [value for value in values if value is not None]
    return round(median(known)) if known else None


def _limit(followup) -> datetime:
    """The moment it becomes late, the CRM's own rule: the end of its day, or 30 minutes after its time."""
    if followup.due_time is None:
        return timezone.make_aware(datetime.combine(followup.due_on + timedelta(days=1), time.min))
    return timezone.make_aware(datetime.combine(followup.due_on, followup.due_time)) + GRACE


def _by_week(contacts: list, last: date) -> list[dict]:
    """The newest 8 weeks up to the period's last day, whatever its length."""
    start = last - timedelta(days=(last.weekday() - SATURDAY) % 7)
    rows = []
    for back in reversed(range(WEEKS)):
        first = start - timedelta(days=7 * back)
        kinds = Counter(row.kind for row in _within(contacts, first, min(first + timedelta(days=6), last)))
        rows.append(
            {
                "from": first.isoformat(),
                "calls": kinds["call"],
                "whatsapp": kinds["whatsapp"],
                "meetings": kinds["meeting"] + kinds["demo"],
            }
        )
    return rows


def _by_speed(came: list, waits: dict) -> list[dict]:
    """The leads that came in by how long the first contact took, and how many of them are won by now."""
    found: dict = defaultdict(list)
    for row in came:
        if (wait := waits[row.id]) is not None:
            found[SPEEDS[0] if wait < 60 else SPEEDS[1] if wait <= 1_440 else SPEEDS[2]].append(row.won)
    return [
        {
            "speed": name,
            "leads": len(found[name]),
            "won": sum(found[name]),
            "won_bp": _bp(sum(found[name]), len(found[name])),
        }
        for name in SPEEDS
    ]


def _call_times(calls: list) -> dict:
    """The share of calls that reached the lead, by weekday (0 is Monday) and two hours of the Cairo day."""
    found: dict = defaultdict(list)
    for row in calls:
        at = timezone.localtime(row.at)
        found[(at.weekday(), at.hour - at.hour % SLOT)].append(_reached(row))
    rows = [
        {
            "weekday": weekday,
            "hour": hour,
            "calls": len(held),
            "answered_bp": _bp(sum(held), len(held)) if len(held) >= MIN_CALLS else None,
        }
        for (weekday, hour), held in sorted(found.items())
    ]
    known = [row for row in rows if row["answered_bp"] is not None]
    best = max(known, key=lambda row: (row["answered_bp"], row["calls"]), default=None)
    return {"min_calls": MIN_CALLS, "slot_hours": SLOT, "best": best, "rows": rows}


def _contacts_to_win(won: list, by_lead: dict) -> list[dict]:
    """The leads won in the period by the contacts logged before that."""
    counts: Counter = Counter()
    for lead in won:
        n = sum(row.at <= lead.converted_at for row in by_lead[lead.id])
        counts[CONTACTS[min((n + 1) // 2, 4)]] += 1
    return [{"contacts": name, "won": counts[name]} for name in CONTACTS]


def _sellers(done: list, came: list, waits: dict, won: list, late: list, leads: list) -> list[dict]:
    """What each person logged; the leads won, the first contact and the late follow-ups are those assigned to them."""
    names, own = {}, defaultdict(list)
    for row in done:
        names[row.author_id] = row.author
        own[row.author_id].append(row)
    answers, wins, overdue = defaultdict(list), Counter(), Counter()
    for row in came:
        if row.assignee_id and waits[row.id] is not None:
            names[row.assignee_id] = row.assignee
            answers[row.assignee_id].append(waits[row.id])
    for row in won:
        if row.assignee_id:
            names[row.assignee_id] = row.assignee
            wins[row.assignee_id] += 1
    for row in late:
        names[row.assignee_id] = row.assignee
        overdue[row.assignee_id] += 1
    is_won, rows = {row.id for row in leads if row.won}, []
    for pk, name in names.items():
        calls = [row for row in own[pk] if row.kind == "call"]
        shown = {row.lead for row in own[pk] if row.kind == "demo" and _held(row)}
        rows.append(
            {
                "seller": {"id": str(pk), "name": name},
                "calls": len(calls),
                "answered_bp": _bp(sum(map(_reached, calls)), len(calls)),
                "whatsapp": sum(row.kind == "whatsapp" for row in own[pk]),
                "demos": len(shown),
                "won": wins[pk],
                "won_of_demos_bp": _bp(len(shown & is_won), len(shown)),
                "first_response_minutes": _median(answers[pk]),
                "overdue": overdue[pk],
            }
        )
    return sorted(rows, key=lambda row: (-row["calls"], row["seller"]["name"].casefold()))


def _on_time(followups: list, month: date, now: datetime) -> dict:
    """The follow-ups due in the month that are done or late: how many were done before they were late."""
    held = [row for row in followups if month_of(row.due_on) == month and (row.done_at or _limit(row) <= now)]
    good = sum(bool(row.done_at) and row.done_at < _limit(row) for row in held)
    return {"month": f"{month:%Y-%m}", "due": len(held), "on_time": good, "bp": _bp(good, len(held))}


def _demos(contacts: list, followups: list, month: date) -> dict:
    """Leads with a demo in the month, planned or logged, and those that had it. A lead counts once."""
    logged = [row for row in contacts if row.kind == "demo" and month_of(_day(row.at)) == month]
    planned = {row.lead for row in followups if row.kind == "demo" and month_of(row.due_on) == month}
    return {
        "month": f"{month:%Y-%m}",
        "booked": len(planned | {row.lead for row in logged}),
        "held": len({row.lead for row in logged if _held(row)}),
    }
