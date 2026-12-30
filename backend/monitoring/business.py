"""A client's business numbers (design/observability.md §2.2, §3, §4, §7.3; decisions 21, 22 and 33; PR O5).

**Written** by the ingest (``record``) from an accepted report (live, or late and at most 1 hour old, §5.5) of the
client's **business source** server only: a report of any other server of the same client keeps its business values
out, so nothing is counted twice. Business values go nowhere else: not into ``ServerHealth``, a ``ReportSample``, an
alert text or any answer a server permission can read.

**One row per client per day** (``BusinessDay``). The day is the Africa/Cairo date (the panel's ``TIME_ZONE``) of the
report's sample time (receive time minus ``age_s``, §5.4: a wrong server clock cannot move it); the platform resets its
per-day counters at Cairo midnight. The row is a rollup of the day's reports: a report replaces the stored values,
totals and per-day counters alike, only if its sample time is not older than the stored one. **A value it does not have
(``null``, or an older schema) leaves the day's last measured one**: a module that could not be read once must not lose
the day. A measured 0 replaces. Only when the client's source changed to another server is the whole row replaced. A
late report can fill a day that has no row, or a value nobody measured that day, never overwrite a newer one.

**Read** (``overview``) with ``clients.business_metrics`` only: the latest row, the last 30 days and the last 12 months.
Month values: per-day counters and orders are summed over the month's rows; the totals (students, active 7 d / 30 d)
are the month's last row's; what holds for one day only (``ACTIVITY_DAILY``) is in no month. The latest row also has its
courses and its orders by gateway and status. Counts and sums only: no row names a person.

With ``period`` (``core.periods``) ``days`` and ``months`` cover the period: ``days`` when it is at most ``DAY_SERIES``
days long (else empty), ``months`` the newest ``MAX_MONTHS`` of its months (``series_truncated``), each month summing
only the period's days, in the database.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from itertools import count
from typing import Any

from django.db import IntegrityError, transaction
from django.db.models import BigIntegerField, Count, F, FloatField, Max, Min, Q, Sum
from django.db.models.fields.json import KT
from django.db.models.functions import Cast, TruncMonth
from django.utils import timezone

from core.periods import MAX_MONTHS, Period, months_between
from fleet.models import Client, Server, counted_days, in_totals

from .models import ACTIVITY_COUNTERS as COUNTERS
from .models import ACTIVITY_FIELDS as FIELDS
from .models import ACTIVITY_TOTALS as TOTALS
from .models import BusinessDay

DAYS = 30
MONTHS = 12
STALE_DAYS = 2  # a client silent for longer has no present totals
DAY_SERIES = 92  # the longest period answered day by day


def day_of(moment: datetime) -> date:
    """The Africa/Cairo date (``settings.TIME_ZONE``) of a sample time."""
    return timezone.localdate(moment)


def _values(business: dict) -> dict:
    speaking = business.get("speaking") or {}  # absent before /4, null when the module is off
    return {
        "students_total": business["students_total"],
        "active_7d": business["active_7d"],
        "active_30d": business["active_30d"],
        "registrations": business["registrations_day"],
        "orders": None if business["orders"] is None else [dict(order) for order in business["orders"]],
        "watch_hours": business["watch_hours_day"],
        "exam_attempts": business["exam_attempts_day"],
        "interactive_answers": business["interactive_answers_day"],
        "daily_actions": business["daily_actions"],
        **{
            name: business.get(name)
            for name in (
                "active_1d",
                "paying_students",
                "courses_published",
                "enrollments_total",
                "courses",
                "orders_by",
            )
        },
        "enrollments": business.get("enrollments_day"),
        "lectures_watched": business.get("lectures_watched_day"),
        "lecture_completions": business.get("lecture_completions_day"),
        "exam_submissions": business.get("exam_submissions_day"),
        "speaking_students": speaking.get("students_day"),
        "speaking_students_30d": speaking.get("students_30d"),
        "speaking_students_month": speaking.get("students_month"),
        "speaking_students_total": speaking.get("students_total"),
        "speaking_attempts": speaking.get("attempts_day"),
        "speaking_minutes": speaking.get("minutes_day"),
        "speaking_refused_no_minutes": speaking.get("refused_no_minutes_day"),
        "speaking_refused_service": speaking.get("refused_service_day"),
        "speaking_score_avg": speaking.get("score_avg_day"),
    }


# what names one entry of a list, so that its unknown numbers can be kept too
_ENTRY_KEYS = {"orders": ("currency",), "orders_by": ("gateway", "status", "currency"), "courses": ("id",)}


def _kept(name: str, new, old):
    """``new``, with what it does not know taken from ``old``, the same day's earlier report."""
    if new is None:
        return old
    if name not in _ENTRY_KEYS or not old:
        return new

    def key(entry):
        return tuple(entry.get(part) for part in _ENTRY_KEYS[name])

    before = {key(entry): entry for entry in old}
    return [
        {part: before.get(key(entry), {}).get(part) if value is None else value for part, value in entry.items()}
        for entry in new
    ]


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
    if row is None:
        return False
    same_source = row.server_id == server.pk
    if sampled_at < row.sampled_at:  # an older report never overwrites a newer one; it may know what that one did not
        missing = [name for name in _values(business) if getattr(row, name) is None and values[name] is not None]
        if not same_source or not missing:
            return False
        for name in missing:
            setattr(row, name, values[name])
        row.save()
        return True
    for name, value in values.items():
        setattr(row, name, _kept(name, value, getattr(row, name)) if same_source else value)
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
        if row is not None and row.orders is not None
        else []
    )
    data["orders_known"] = row is not None and row.orders is not None  # False: [] is "not measured", not "none"
    return data


def _add(total, value):
    if value is None:
        return total
    return value if total is None else total + value


def _month(rows: list[BusinessDay], first: date) -> dict:
    data = {"month": first.strftime("%Y-%m"), "days": len(rows)}
    data["orders_unknown_days"] = sum(row.orders is None for row in rows)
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
        for order in row.orders or []:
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


# rows whose orders nobody could read: a sum over them looks complete and is not
ORDERS_UNKNOWN = Count("id", filter=Q(orders__isnull=True))


def _order_sums(rows, by=None) -> dict[Any, list[dict]]:
    """Orders per month (or per value of ``by``) and currency, summed by the database over the JSON lists of ``rows``:
    one grouped query per list position (a report holds at most 10 currencies), until a position holds nothing."""
    by = by or TruncMonth("day")
    totals: dict[tuple[Any, str], dict] = {}
    for position in count():
        at = f"orders__{position}__"
        found = list(
            rows.annotate(group=by, currency=KT(f"{at}currency"))
            .filter(currency__isnull=False)
            .values("group", "currency")
            .annotate(
                orders_count=Sum(Cast(KT(f"{at}count"), BigIntegerField())),
                orders_amount=Sum(Cast(KT(f"{at}amount"), FloatField())),
            )
            .order_by()
        )
        if not found:
            break
        for row in found:
            key = (row["group"], row["currency"])
            entry = totals.setdefault(key, {"currency": row["currency"], "count": None, "amount": None})
            entry["count"] = _add(entry["count"], row["orders_count"])
            entry["amount"] = _add(entry["amount"], row["orders_amount"])
    groups: dict[Any, list[dict]] = {}
    for (group, _currency), entry in sorted(totals.items()):
        groups.setdefault(group, []).append({**entry, "amount": _amount(entry["amount"])})
    return groups


def _months_in_database(rows, months: list[date]) -> list[dict]:
    """``_month`` for each of ``months``, the sums made by the database."""
    by_month = rows.annotate(month=TruncMonth("day"))
    sums = {
        row["month"]: row
        for row in by_month.values("month")
        .annotate(n=Count("id"), unread=ORDERS_UNKNOWN, **{f"sum_{name}": Sum(name) for name in COUNTERS})
        .order_by()
    }
    last = {row["month"]: row for row in by_month.order_by("month", "-day").distinct("month").values("month", *TOTALS)}
    orders = _order_sums(rows)
    out = []
    for first in months:
        data = {"month": first.strftime("%Y-%m"), "days": sums.get(first, {}).get("n", 0)}
        data["orders_unknown_days"] = sums.get(first, {}).get("unread", 0)
        for name in TOTALS:
            data[name] = last.get(first, {}).get(name)
        for name in COUNTERS:
            total = sums.get(first, {}).get(f"sum_{name}")
            data[name] = round(total, 2) if isinstance(total, float) else total
        data["orders"] = orders.get(first, [])
        out.append(data)
    return out


def _latest(days) -> dict | None:
    latest = days.order_by("-day").first()
    if latest is None:
        return None
    return {
        **_day(latest, latest.day),
        "courses": latest.courses,
        "orders_by": latest.orders_by,
        "sampled_at": latest.sampled_at.isoformat(),
    }


def _over_period(days, today: date, period: Period) -> dict:
    first = period.since(days.aggregate(day=Min("day"))["day"])
    months = months_between(first, period.last)
    shown = months[-MAX_MONTHS:]
    rows = days.filter(day__gte=max(first, shown[0]), day__lte=period.last)
    series = []
    length = (period.last - first).days + 1
    if length <= DAY_SERIES:
        by_day = {row.day: row for row in rows.order_by("day")}
        series = [_day(by_day.get(day), day) for day in (first + timedelta(days=n) for n in range(length))]
    return {
        "today": today.isoformat(),
        "latest": _latest(days),
        "days": series,
        "months": _months_in_database(rows, shown),
        "period": period.data(first),
        "series_truncated": len(shown) < len(months),
    }


def overview(days, today: date, period: Period | None = None) -> dict:
    """``days``: the client's ``BusinessDay`` rows, already scoped with ``for_user``. ``today``: the Cairo date."""
    if period is not None:
        return _over_period(days, today, period)
    firsts = _months_back(today, MONTHS)
    rows = list(days.filter(day__gte=firsts[0], day__lte=today).order_by("day"))
    by_day = {row.day: row for row in rows}
    recent = [today - timedelta(days=offset) for offset in range(DAYS - 1, -1, -1)]
    months = []
    for index, first in enumerate(firsts):
        end = firsts[index + 1] if index + 1 < len(firsts) else today + timedelta(days=1)
        months.append(_month([row for row in rows if first <= row.day < end], first))
    return {
        "today": today.isoformat(),
        "latest": _latest(days),
        "days": [_day(by_day.get(day), day) for day in recent],
        "months": months,
    }


MEASURED_DAYS = 7  # a client whose newest number is older than this is not measured


def students_near(user, day: date, client=None) -> tuple[dict, int, int]:
    """``({client id: students}, clients measured, clients there are)`` at the end of ``day``: each client's newest
    known total of the week that ends with it, over the clients that count that day (``fleet.models.in_totals``).
    ``client``: that one alone, counted or not, archived or not. An archived one is in no total."""
    # guard: unscoped-ok: the number of clients, for a reader of every client's business numbers
    clients = Client.objects.all()
    if client is None:
        clients = in_totals(clients.exclude(status=Client.Status.ARCHIVED), day)
    else:
        clients = clients.filter(pk=client.pk)
    rows = counted_days(BusinessDay.objects.for_user(user, "clients.business_metrics")).filter(
        day__gt=day - timedelta(days=MEASURED_DAYS), day__lte=day, students_total__isnull=False
    )
    rows = rows.filter(client__in=clients).order_by("client_id", "-day").distinct("client_id")
    found = dict(rows.values_list("client_id", "students_total"))
    return found, len(found), clients.count()


# --- the clients' health (reports.health): the days' numbers of many clients at once ---------------------------------

HEALTH_FIELDS = (
    "students_total",
    "active_7d",
    "active_30d",
    "courses_published",
    "exam_attempts",
    "interactive_answers",
    "orders_by",
    "speaking_attempts",
    "speaking_minutes",
    "speaking_students_30d",
    "speaking_score_avg",
)


def daily_reports(user, clients: list, first: date, last: date) -> dict:
    """``{client id: {day: its numbers}}``, read once for every day the caller asks about. A day before a counted
    client went live is not there; which clients count is the caller's choice (``fleet.models.in_totals``)."""
    rows = counted_days(BusinessDay.objects.for_user(user, "clients.business_metrics"))
    rows = rows.filter(client__in=clients, day__range=(first, last)).order_by()
    found: dict = {}
    for row in rows.values("client_id", "day", *HEALTH_FIELDS):
        found.setdefault(row.pop("client_id"), {})[row.pop("day")] = row
    return found


def last_report_days(user, clients: list, day: date) -> dict:
    """``{client id: the last day it reported}``, ``day`` or before, however long ago: when it was last heard of, so a
    day before it went live is one too."""
    rows = BusinessDay.objects.for_user(user, "clients.business_metrics").filter(client__in=clients, day__lte=day)
    return dict(rows.order_by().values("client_id").annotate(seen=Max("day")).values_list("client_id", "seen"))


def newest_report(reports: dict, day: date) -> dict | None:
    """The newest day of the week ending with ``day`` that knows the students and the active ones, else ``None``."""
    for back in range(MEASURED_DAYS):
        row = reports.get(day - timedelta(days=back))
        if row and None not in (row["students_total"], row["active_7d"], row["active_30d"]):
            return row
    return None


def _window(reports: dict, day: date, days: int) -> list[dict]:
    return [row for back in range(days) if (row := reports.get(day - timedelta(days=back)))]


def _any(values) -> bool | None:
    """Whether any is above zero; ``None``: none is known."""
    known = [value for value in values if value is not None]
    return any(value > 0 for value in known) if known else None


def features_used(reports: dict, day: date, days: int) -> dict:
    """What was really used in the ``days`` ending with ``day``; ``None`` for what no report says."""
    rows = _window(reports, day, days)
    paid = [
        None if row["orders_by"] is None else sum(o["count"] or 0 for o in row["orders_by"] if o["status"] == "paid")
        for row in rows
    ]
    return {
        "courses": _any(row["courses_published"] for row in rows),
        "exams": _any(row["exam_attempts"] for row in rows),
        "video_questions": _any(row["interactive_answers"] for row in rows),
        "payments": _any(paid),
        "khatwa_ai": _any(row["speaking_attempts"] for row in rows),
    }


def speaking_minutes(reports: dict, day: date, days: int) -> float | None:
    """The Khatwa AI minutes of the ``days`` ending with ``day``; ``None`` when no report says (the module is off)."""
    known = [row["speaking_minutes"] for row in _window(reports, day, days) if row["speaking_minutes"] is not None]
    return round(sum(known), 1) if known else None


def newest_speaking(reports: dict, day: date) -> dict | None:
    """The newest day of the week ending with ``day`` that has Khatwa AI numbers, else ``None``."""
    for back in range(MEASURED_DAYS):
        row = reports.get(day - timedelta(days=back))
        if row and row["speaking_students_30d"] is not None:
            return row
    return None


def first_speaking_day(user, client=None) -> date | None:
    """The first day with Khatwa AI numbers of the clients that count, and of ``client``, counted or not."""
    # guard: unscoped-ok: the ids of the clients that count, for a reader of every client's business numbers
    mine = Q(client__in=in_totals(Client.objects.all()))
    if client is not None:
        mine |= Q(client=client.pk)
    rows = counted_days(BusinessDay.objects.for_user(user, "clients.business_metrics")).filter(mine)
    return rows.filter(speaking_attempts__isnull=False).aggregate(day=Min("day"))["day"]


# --- the whole company -----------------------------------------------------------------------------------------------


def _tidy(value):
    return round(value, 2) if isinstance(value, float) else value


def _sum_fields(names) -> dict:
    return {f"sum_{name}": Sum(name) for name in names}


def company(days, clients: list[dict], today: date, period: Period) -> dict:
    """Every client together, and each one. ``days``: the ``BusinessDay`` rows of ``clients``, already scoped.

    A client's row: its counters summed over the period and its totals as of its last day in it. ``totals`` adds the
    clients that measured a value and ``measured`` says how many did, so a missing one is never a silent 0. A client
    whose last day is more than STALE_DAYS before the period's end keeps its own row (``stale``) and its counters, but
    its old totals are not added to the others' present ones; ``stale_clients`` says how many. A student of two clients
    is two students: each client's platform is its own. A day's or a month's sums hold the clients that
    reported then (``clients``). ``orders_unknown_days``: the days of one
    client whose orders could not be read. The average score is of one client's day only and is in none of them."""
    first = period.since(days.aggregate(day=Min("day"))["day"])
    rows = days.filter(day__gte=first, day__lte=period.last)
    sums = {
        row["client_id"]: row
        for row in rows.values("client_id")
        .annotate(n=Count("id"), unread=ORDERS_UNKNOWN, **_sum_fields(COUNTERS))
        .order_by()
    }
    last = {row.client_id: row for row in rows.order_by("client_id", "-day").distinct("client_id")}
    orders = _order_sums(rows, F("client_id"))
    table = []
    for client in clients:
        pk = client["id"]
        row = {**client, "id": str(pk), "days": sums.get(pk, {}).get("n", 0)}
        row["last_day"] = last[pk].day.isoformat() if pk in last else None
        row["stale"] = pk in last and last[pk].day < period.last - timedelta(days=STALE_DAYS)
        row.update({name: getattr(last[pk], name) if pk in last else None for name in TOTALS})
        row.update({name: _tidy(sums.get(pk, {}).get(f"sum_{name}")) for name in COUNTERS})
        row["orders"] = orders.get(pk, [])
        row["orders_unknown_days"] = sums.get(pk, {}).get("unread", 0)
        table.append(row)
    totals, measured = {}, {}
    for name in (*TOTALS, *COUNTERS):
        counted = [row for row in table if not (name in TOTALS and row["stale"])]
        known = [row[name] for row in counted if row[name] is not None]
        totals[name], measured[name] = (_tidy(sum(known)) if known else None), len(known)
    totals["orders"] = _all_orders(orders.values())
    totals["orders_unknown_days"] = sum(row["orders_unknown_days"] for row in table)  # of one client each
    months = months_between(first, period.last)
    return {
        "today": today.isoformat(),
        "period": period.data(first),
        "totals": totals,
        "measured": measured,
        "stale_clients": sum(row["stale"] for row in table),
        "clients": table,
        "days": _company_days(rows, first, period.last),
        "months": _company_months(rows, months[-MAX_MONTHS:]),
        "series_truncated": len(months) > MAX_MONTHS,
    }


def _all_orders(groups) -> list[dict]:
    entries: dict[str, dict] = {}
    for order in (order for group in groups for order in group):
        entry = entries.setdefault(order["currency"], {"currency": order["currency"], "count": None, "amount": None})
        entry["count"] = _add(entry["count"], order["count"])
        entry["amount"] = _add(entry["amount"], order["amount"])
    return [{**entry, "amount": _amount(entry["amount"])} for _, entry in sorted(entries.items())]


def _company_days(rows, first: date, last: date) -> list[dict]:
    """Day by day, for a period of at most ``DAY_SERIES`` days (else empty)."""
    length = (last - first).days + 1
    if length > DAY_SERIES:
        return []
    names = [name for name in FIELDS if name != "speaking_score_avg"]
    sums = {
        row["day"]: row
        for row in rows.values("day").annotate(n=Count("id"), unread=ORDERS_UNKNOWN, **_sum_fields(names)).order_by()
    }
    orders = _order_sums(rows, F("day"))
    return [
        {
            "day": day.isoformat(),
            "clients": sums.get(day, {}).get("n", 0),
            **{name: _tidy(sums.get(day, {}).get(f"sum_{name}")) for name in names},
            "orders": orders.get(day, []),
            "orders_unknown_days": sums.get(day, {}).get("unread", 0),
        }
        for day in (first + timedelta(days=n) for n in range(length))
    ]


def _company_months(rows, months: list[date]) -> list[dict]:
    """The counters only: a month's total of students would need each client's own last day."""
    rows = rows.filter(day__gte=months[0])
    by_month = rows.annotate(month=TruncMonth("day")).values("month")
    sums = {
        row["month"]: row
        for row in by_month.annotate(
            n=Count("client_id", distinct=True), unread=ORDERS_UNKNOWN, **_sum_fields(COUNTERS)
        ).order_by()
    }
    orders = _order_sums(rows)
    return [
        {
            "month": first.strftime("%Y-%m"),
            "clients": sums.get(first, {}).get("n", 0),
            **{name: _tidy(sums.get(first, {}).get(f"sum_{name}")) for name in COUNTERS},
            "orders": orders.get(first, []),
            "orders_unknown_days": sums.get(first, {}).get("unread", 0),
        }
        for first in months
    ]
