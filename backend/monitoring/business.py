"""A client's business numbers (design/observability.md §2.2, §3, §4, §7.3; decisions 21, 22 and 33; PR O5).

**Written** by the ingest (``record``) from an accepted report (live, or late and at most 1 hour old, §5.5) of the
client's **business source** server only: a report of any other server of the same client keeps its business values
out, so nothing is counted twice. Business values go nowhere else: not into ``ServerHealth``, a ``ReportSample``, an
alert text or any answer a server permission can read.

**One row per client per day** (``BusinessDay``). The day is the Africa/Cairo date (the panel's ``TIME_ZONE``) of the
report's sample time (receive time minus ``age_s``, §5.4: a wrong server clock cannot move it); the platform resets its
per-day counters at Cairo midnight. The row is a rollup of the day's reports: a report replaces the whole row, totals
and per-day counters alike, only if its sample time is not older than the stored one. A late report can fill a day that
has no row, never overwrite a newer one. A report whose ``business`` is ``null`` (not measured) changes nothing.

**Read** (``overview``) with ``clients.business_metrics`` only: the latest row, the last 30 days and the last 12 months.
Month values: per-day counters and orders are summed over the month's rows; the totals (students, active 7 d / 30 d)
are the month's last row's. Counts and sums only: no row names a person.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone

from fleet.models import Server

from .models import BusinessDay

DAYS = 30
MONTHS = 12
TOTALS = ("students_total", "active_7d", "active_30d")
COUNTERS = ("registrations", "watch_hours", "exam_attempts", "interactive_answers", "daily_actions")
FIELDS = (*TOTALS, *COUNTERS)


def day_of(moment: datetime) -> date:
    """The Africa/Cairo date (``settings.TIME_ZONE``) of a sample time."""
    return timezone.localdate(moment)


def _values(business: dict) -> dict:
    return {
        "students_total": business["students_total"],
        "active_7d": business["active_7d"],
        "active_30d": business["active_30d"],
        "registrations": business["registrations_day"],
        "orders": [dict(order) for order in business["orders"]],
        "watch_hours": business["watch_hours_day"],
        "exam_attempts": business["exam_attempts_day"],
        "interactive_answers": business["interactive_answers_day"],
        "daily_actions": business["daily_actions"],
    }


def record(server: Server, report: dict, sampled_at: datetime) -> bool:
    """Keeps the report's business values for the server's client if the server is that client's business source.
    Runs inside the ingest's transaction, after its other locks (the ``BusinessDay`` row is the last lock before the
    alerts). Returns whether a row was written."""
    business = report.get("business")
    client = server.client if server.client_id else None
    if business is None or client is None or client.business_source_id != server.pk:
        return False
    values = {**_values(business), "server": server, "sampled_at": sampled_at}
    day = day_of(sampled_at)
    # guard: unscoped-ok: system write by the ingest, one row per client and day
    rows = BusinessDay.objects.select_for_update().filter(client=client, day=day)
    row = rows.first()
    if row is None:
        try:
            with transaction.atomic():  # a savepoint: another source wrote the day meanwhile (a source change)
                BusinessDay.objects.create(client=client, day=day, **values)  # guard: unscoped-ok: system write
            return True
        except IntegrityError:
            row = rows.first()
    if row is None or sampled_at < row.sampled_at:
        return False  # an older report never overwrites a newer one
    for name, value in values.items():
        setattr(row, name, value)
    row.save()
    return True


# --- reading ---------------------------------------------------------------------------------------------------------


def _amount(value) -> float | None:
    return None if value is None else round(float(value), 2)


def _day(row: BusinessDay | None, day: date) -> dict:
    data = {"day": day.isoformat()}
    for name in FIELDS:
        data[name] = getattr(row, name) if row is not None else None
    data["orders"] = (
        [
            {"currency": o["currency"], "count": o["count"], "amount": _amount(o["amount"])}
            for o in sorted(row.orders, key=lambda order: order["currency"])
        ]
        if row is not None
        else []
    )
    return data


def _add(total, value):
    if value is None:
        return total
    return value if total is None else total + value


def _month(rows: list[BusinessDay], first: date) -> dict:
    data = {"month": first.strftime("%Y-%m"), "days": len(rows)}
    last = rows[-1] if rows else None
    for name in TOTALS:
        data[name] = getattr(last, name) if last is not None else None
    for name in COUNTERS:
        total = None
        for row in rows:
            total = _add(total, getattr(row, name))
        data[name] = round(total, 2) if isinstance(total, float) else total
    orders: dict[str, dict] = {}
    for row in rows:
        for order in row.orders:
            entry = orders.setdefault(order["currency"], {"currency": order["currency"], "count": None, "amount": None})
            entry["count"] = _add(entry["count"], order["count"])
            entry["amount"] = _add(entry["amount"], order["amount"])
    data["orders"] = [
        {**entry, "amount": _amount(entry["amount"])} for _, entry in sorted(orders.items(), key=lambda item: item[0])
    ]
    return data


def _months_back(today: date, count: int) -> list[date]:
    year, month = today.year, today.month
    firsts = []
    for _ in range(count):
        firsts.append(date(year, month, 1))
        year, month = (year, month - 1) if month > 1 else (year - 1, 12)
    return list(reversed(firsts))


def overview(days, today: date) -> dict:
    """``days``: the client's ``BusinessDay`` rows, already scoped with ``for_user``. ``today``: the Cairo date."""
    firsts = _months_back(today, MONTHS)
    rows = list(days.filter(day__gte=firsts[0], day__lte=today).order_by("day"))
    by_day = {row.day: row for row in rows}
    latest = days.order_by("-day").first()
    recent = [today - timedelta(days=offset) for offset in range(DAYS - 1, -1, -1)]
    months = []
    for index, first in enumerate(firsts):
        end = firsts[index + 1] if index + 1 < len(firsts) else today + timedelta(days=1)
        months.append(_month([row for row in rows if first <= row.day < end], first))
    return {
        "today": today.isoformat(),
        "latest": {**_day(latest, latest.day), "sampled_at": latest.sampled_at.isoformat()} if latest else None,
        "days": [_day(by_day.get(day), day) for day in recent],
        "months": months,
    }
