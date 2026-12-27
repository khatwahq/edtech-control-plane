"""Reports, Client health (docs/design/reports.md §3, Screen 77): a score out of 100 for each client from four numbers
the panel already has, and what it is made of.

===========  ======  ==========================================================================================
part         points  full marks
===========  ======  ==========================================================================================
activity     40      40% of all students active in the last 7 days; less in proportion
growth       25      the students active in 30 days grew 15% over 30 days; no change is 10, a fall of 10% is 0
payment      20      nothing late; none left when the oldest open invoice is 30 days late
features     15      every feature the platform reports is used; less in proportion
===========  ======  ==========================================================================================

A client that sent no report in the 7 days before the day has **no score**: its numbers are ``None``, never zero. Nor
has one that reports and has no student yet, for the reason ``no_students``. A
part that alone is not known (a client younger than 30 days has no growth) is left out, and the others are scaled up to
100; ``parts`` then has ``None`` for it."""

from __future__ import annotations

from datetime import date, timedelta

from core.periods import Period, last_months, next_month
from finance import services as finance
from fleet.models import Client
from monitoring import services as monitoring

POINTS = {"activity": 40, "growth": 25, "payment": 20, "features": 15}
ACTIVE_FULL, GROWTH_FULL, GROWTH_NONE, LATE_NONE = 0.40, 0.15, -0.10, 30
HEALTHY, WATCH = 75, 55
STATES = ("at_risk", "watch", "healthy", "not_measured")
SERIES, SERIES_MAX = 6, 24
GROWTH_DAYS = 30
FEW_ACTIVE, FALL, GROWING = 0.20, -0.10, 0.05  # what is worth a sentence
# how a feature's use shows in the daily report; the platform reports nothing of the others
FEATURES = ("courses", "exams", "video_questions", "payments", "khatwa_ai")
NOT_REPORTED = ("codes", "community", "parents", "certificates")


def _clamp(value: float) -> float:
    return min(max(value, 0.0), 1.0)


def _parts(facts: dict) -> dict:
    """Each part from 0 to 1, or ``None``."""
    share, growth, used = facts["active_share"], facts["growth"], facts["features"]
    known = [value for value in used.values() if value is not None]
    return {
        "activity": None if share is None else _clamp(share / ACTIVE_FULL),
        "growth": None if growth is None else _clamp((growth - GROWTH_NONE) / (GROWTH_FULL - GROWTH_NONE)),
        "payment": _clamp(1 - facts["late_days"] / LATE_NONE),
        "features": sum(known) / len(known) if known else None,
    }


def score(facts: dict) -> tuple[int | None, dict]:
    """``(score, points of each part)``. Without the activity there is no score: the rest alone would say little."""
    parts = _parts(facts)
    if parts["activity"] is None:
        return None, dict.fromkeys(POINTS)
    known = {name: value for name, value in parts.items() if value is not None}
    whole = sum(POINTS[name] for name in known)
    total = round(100 * sum(POINTS[name] * value for name, value in known.items()) / whole)
    return total, {name: None if parts[name] is None else round(POINTS[name] * parts[name]) for name in POINTS}


def state(total: int | None) -> str:
    if total is None:
        return "not_measured"
    return "healthy" if total >= HEALTHY else "watch" if total >= WATCH else "at_risk"


def reasons(facts: dict) -> list[str]:
    """What to say about the client first, as codes; the page has the numbers beside them."""
    if facts["active_share"] is None:
        return ["no_report" if facts["students"] is None else "no_students"]
    growth = facts["growth"]
    found = [
        ("active_fell", growth is not None and growth <= FALL),
        ("few_active", facts["active_share"] < FEW_ACTIVE),
        ("invoice_late", facts["late_days"] > 0),
        ("growing", growth is not None and growth >= GROWING),
    ]
    return [code for code, holds in found if holds] or ["steady"]


def _facts(reports: dict, late: dict, client, day: date) -> dict:
    """``reports``: ``{day: row}`` of the client."""
    now = monitoring.newest_report(reports, day)
    before = monitoring.newest_report(reports, day - timedelta(days=GROWTH_DAYS))
    use = monitoring.features_used(reports, day, GROWTH_DAYS) if now else dict.fromkeys(FEATURES)
    students, week, month = (now[name] if now else None for name in ("students_total", "active_7d", "active_30d"))
    then = before["active_30d"] if before else None
    return {
        "students": students,
        "active_7d": week,
        "active_30d": month,
        "active_share": week / students if students and week is not None else None,
        "growth": (month - then) / then if then and month is not None else None,
        "features": use,
        "late_days": late.get(client, 0),
        "ai_minutes_30d": monitoring.speaking_minutes(reports, day, GROWTH_DAYS) if now else None,
    }


def _bp(value: float | None) -> int | None:
    return None if value is None else round(value * 10_000)


def report(user, period: Period, client: Client | None = None) -> dict:
    """The caller holds ``clients.business_metrics`` and ``finance.view`` at scope all."""
    day = min(period.last, finance.cairo_today())
    first = period.first or day
    months = last_months(first, day, SERIES)[-SERIES_MAX:]
    ends = [min(next_month(month) - timedelta(days=1), day) for month in months]
    # guard: unscoped-ok: every client's name, for a reader of every client's numbers and invoices
    clients = Client.objects.exclude(status=Client.Status.ARCHIVED).order_by("name", "pk")
    if client is not None:
        clients = clients.filter(pk=client.pk)
    clients = list(clients)
    held = monitoring.daily_reports(user, [row.pk for row in clients], ends[0] - timedelta(days=2 * GROWTH_DAYS), day)
    late = {end: finance.days_late(user, end) for end in {*ends, day}}
    last_seen = monitoring.last_report_days(user, [row.pk for row in clients], day)

    rows, trend = [], {end: dict.fromkeys(STATES, 0) for end in ends}
    for row in clients:
        mine = held.get(row.pk, {})
        for end in ends:
            if row.created_at.date() <= end:  # not a client yet: not in that month
                trend[end][state(score(_facts(mine, late[end], row.pk, end))[0])] += 1
        facts = _facts(mine, late[day], row.pk, day)
        total, points = score(facts)
        seen = last_seen.get(row.pk)
        rows.append(
            {
                "client": {"id": str(row.pk), "name": row.name},
                "score": total,
                "state": state(total),
                "points": points,
                "reasons": reasons(facts),
                "students": facts["students"],
                "active_7d": facts["active_7d"],
                "active_30d": facts["active_30d"],
                "active_share_bp": _bp(facts["active_share"]),
                "growth_bp": _bp(facts["growth"]),
                "last_report": seen.isoformat() if seen else None,
                "features": facts["features"],
                "ai_minutes_30d": facts["ai_minutes_30d"],
                "days_late": facts["late_days"],
            }
        )
    rows.sort(key=lambda row: (row["score"] is None, row["score"] or 0, row["client"]["name"].casefold()))
    return {
        "period": period.data(first),
        "as_of": day.isoformat(),
        "client": {"id": str(client.pk), "name": client.name} if client else None,
        "measured": sum(row["students"] is not None for row in rows),
        "clients": len(rows),
        "counts": {name: sum(row["state"] == name for row in rows) for name in STATES},
        "rows": rows,
        "totals": {name: _total(rows, name) for name in ("students", "active_7d", "active_30d", "ai_minutes_30d")},
        "by_month": [{"month": f"{month:%Y-%m}", **trend[end]} for month, end in zip(months, ends, strict=True)],
        "features": {
            "used_by": {name: _used_by(rows, name) for name in FEATURES},
            "not_reported": list(NOT_REPORTED),
        },
        "rules": {"points": POINTS, "healthy_from": HEALTHY, "watch_from": WATCH},
    }


def _total(rows: list[dict], name: str):
    known = [row[name] for row in rows if row[name] is not None]
    return sum(known) if known else None


def _used_by(rows: list[dict], name: str) -> dict:
    """How many clients use the feature, of those whose report tells."""
    known = [row["features"][name] for row in rows if row["features"][name] is not None]
    return {"clients": sum(known), "of": len(known)}
