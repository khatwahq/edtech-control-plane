"""Reports, Khatwa AI (docs/design/reports.md §4, Screen 79). Two sources, side by side and never mixed:

- the **platforms'** daily reports: minutes, recordings, students and the average score, by day;
- the **Khatwa AI service** and its plans, through ``aireviewer``: revenue, cost, margin and the minutes left, in US
  dollars. When the service is off or does not answer, that part is ``None`` with ``why``, and the page still opens.

The platforms' numbers are of the clients that count (``.clients``), from the day each went live. The service's money is
the Money tab's own, of every client: what was charged and what it cost is real whoever it was for."""

from __future__ import annotations

from datetime import date, timedelta

from aireviewer import services as ai
from core.periods import Period, compared_with, last_months
from finance import services as finance
from fleet.models import Client, counted_from
from monitoring import services as monitoring

from .clients import asked_client, clients_of
from .money import change_bp

SERIES, SERIES_MAX = 6, 24
DAYS_MAX = 92  # a longer period is answered by month only
# questions of the board that no report answers yet: they come with the learning report (docs/design/DATA_LAYER.md §13)
NOT_REPORTED = ("exam_scores_with_and_without", "score_distribution", "recordings_per_student")


def _sum(rows, name: str):
    known = [row[name] for row in rows if row[name] is not None]
    return round(sum(known), 1) if known else None


def _score(rows) -> float | None:
    """The days' averages, weighted by the recordings of each day: an average of averages would be wrong."""
    known = [
        (row["speaking_score_avg"], row["speaking_attempts"])
        for row in rows
        if row["speaking_score_avg"] is not None and row["speaking_attempts"]
    ]
    weight = sum(count for _, count in known)
    return round(sum(score * count for score, count in known) / weight, 1) if weight else None


def _span(reports: dict, first: date, last: date) -> list[dict]:
    return [row for by_day in reports.values() for day, row in by_day.items() if first <= day <= last]


def report(user, period: Period, client: Client | None = None) -> dict:
    """The caller holds ``clients.business_metrics`` at scope all and what the Money tab of Khatwa AI needs."""
    day = min(period.last, finance.cairo_today())
    first = period.since(monitoring.first_speaking_day(user, client))
    before = compared_with(period)
    months = last_months(first, day, SERIES)[-SERIES_MAX:]
    linked = ai.linked_clients(user)
    clients = {row.pk: row for row in clients_of(client, day)}
    if client is not None:
        clients = clients or {client.pk: client}
    start = min(first, months[0], before.first if before else first)
    held = monitoring.daily_reports(user, list(clients), start - timedelta(days=7), day)
    now = {pk: monitoring.newest_speaking(held.get(pk, {}), day) for pk in clients}
    subscribed = [pk for pk in clients if pk in linked]
    money = service_money(user, Period(period.name, first, period.last), client)
    # today, whatever the period: so of the clients that count today
    left = _minutes_left(user, {**clients, **{row.pk: row for row in clients_of(client)}})

    current = _span(held, first, day)
    then = _span(held, before.first, before.last) if before else []
    # live through both spans: a client that went live since the first of them began is not growth
    lasting = {pk for pk, row in clients.items() if before and (counted_from(row) or before.first) <= before.first}
    using = [row for row in now.values() if row]
    students, active = _sum(using, "speaking_students_30d"), _sum(using, "active_30d")
    days = [first + timedelta(days=n) for n in range((day - first).days + 1)] if (day - first).days < DAYS_MAX else []
    return {
        "period": period.data(first),
        "compared_with": before.data(before.first) if before else None,
        "client": asked_client(client),
        "subscribed": len(subscribed),
        "measured": sum(now[pk] is not None for pk in subscribed),
        "minutes": _card(held, lasting, first, day, before, "speaking_minutes"),
        "attempts": _card(held, lasting, first, day, before, "speaking_attempts"),
        "students": {
            "count": students,
            "share_of_active_bp": round(students * 10_000 / active) if students is not None and active else None,
        },
        "score": {"average": _score(current), "previous": _score(then)},
        "by_day": [
            {
                "day": one.isoformat(),
                "minutes": _sum(_span(held, one, one), "speaking_minutes"),
                "attempts": _sum(_span(held, one, one), "speaking_attempts"),
            }
            for one in days
        ],
        "by_month": [_month(held, month, following, day) for month, following in _with_next(months)],
        "provider_cost_per_minute": _cost_per_minute(user, months, client),
        "money": money,
        "minutes_left": left,
        "by_client": _by_client(clients, linked, held, now, money, first, day),
        "not_reported": list(NOT_REPORTED),
    }


def _with_next(months: list[date]):
    return zip(months, [*months[1:], None], strict=True)


def _card(held: dict, lasting: set, first: date, day: date, before: Period | None, name: str) -> dict:
    """``count`` and ``previous`` are of every client that counted then. The change compares only the clients that were
    live through both spans (``compared_clients``)."""
    same = {pk: by_day for pk, by_day in held.items() if pk in lasting}

    def both(reports: dict) -> tuple:
        then = _span(reports, before.first, before.last) if before else []
        return _sum(_span(reports, first, day), name), _sum(then, name)

    current, previous = both(held)
    return {
        "count": current,
        "previous": previous,
        "change_bp": _change(*both(same)),
        "compared_clients": len(lasting) if before else None,
    }


def _change(now, then) -> int | None:
    """``money.change_bp`` in tenths, as minutes have one decimal."""
    return change_bp(None if now is None else round(now * 10), None if then is None else round(then * 10))


def _month(held: dict, month: date, following: date | None, day: date) -> dict:
    rows = _span(held, month, following - timedelta(days=1) if following else day)
    return {
        "month": f"{month:%Y-%m}",
        "minutes": _sum(rows, "speaking_minutes"),
        "attempts": _sum(rows, "speaking_attempts"),
        "score": _score(rows),
    }


def _cost_per_minute(user, months: list[date], client: Client | None) -> list[dict]:
    """What the providers charged us for a minute, in millionths of a dollar, by the month a client's cycle started in:
    from the usage the panel keeps. The service's own server is not in it."""
    used = ai.provider_cost_by_month(user, client.pk if client else None)
    return [
        {"month": f"{month:%Y-%m}", "micro_usd": round(cost * 60_000 / ms) if ms else None}
        for month in months
        for cost, ms in [used.get(month, (0, 0))]
    ]


def service_money(user, period: Period, client: Client | None) -> dict:
    found, why = ai.money_report(user, period)
    empty = {"why": why, "currency": "USD", "exponent": 6, "incomplete": [], "totals": None, "clients": None}
    if found is None:
        return empty
    rows = {str(row.pk): figures for row, figures in found["clients"]}
    if client is not None:
        rows = {pk: figures for pk, figures in rows.items() if pk == str(client.pk)}
    totals = found["totals"] if client is None else rows.get(str(client.pk))
    return {**empty, "incomplete": found["incomplete"], "totals": totals, "clients": rows}


def _minutes_left(user, clients: dict) -> dict:
    """Each client's minutes of the cycle it is in **today**, and the day they run out if it goes on as in the cycle so
    far (``None``: they last until the cycle renews)."""
    found, why = ai.minutes_now(user)
    if found is None:
        return {"why": why, "clients": None}
    rows = []
    for line in found:
        if line["client"] not in clients:
            continue
        rows.append({**line, "client": {"id": str(line["client"]), "name": clients[line["client"]].name}})
    rows.sort(key=lambda row: (row["runs_out_on"] is None, row["runs_out_on"] or "", row["client"]["name"].casefold()))
    return {"why": None, "clients": rows}


def _has_money(figures: dict) -> bool:
    return any(
        figures[name] for name in ("plan_revenue_micro", "packs_revenue_micro", "provider_micro", "server_micro")
    )


def _by_client(clients: dict, linked: set, held: dict, now: dict, money: dict, first: date, day: date) -> list[dict]:
    """The subscribed clients and any other that used it, the most minutes first. A client that is not counted and has
    real money in the period keeps its row (``counted`` false), with its money and none of its numbers."""
    paid, rows = money["clients"] or {}, []
    for pk, client in clients.items():
        used = _span({pk: held.get(pk, {})}, first, day)
        minutes, attempts = _sum(used, "speaking_minutes"), _sum(used, "speaking_attempts")
        if pk not in linked and not attempts and not minutes and str(pk) not in paid:
            continue
        rows.append(
            {
                "client": {"id": str(pk), "name": client.name},
                "counted": client.status != Client.Status.ARCHIVED and counted_from(client) is not None,
                "subscribed": pk in linked,
                "minutes": minutes,
                "attempts": attempts,
                "students": now[pk]["speaking_students_30d"] if now[pk] else None,
                "score": _score(used),
                "money": paid.get(str(pk)),
            }
        )
    others = [pk for pk, figures in paid.items() if pk not in {str(pk) for pk in clients} and _has_money(figures)]
    # guard: unscoped-ok: the names of clients whose AI money the reader reads
    for client in Client.objects.filter(pk__in=others).exclude(status=Client.Status.ARCHIVED):
        rows.append(
            {
                "client": {"id": str(client.pk), "name": client.name},
                "counted": False,
                "subscribed": client.pk in linked,
                **dict.fromkeys(("minutes", "attempts", "students", "score")),
                "money": paid[str(client.pk)],
            }
        )
    return sorted(rows, key=lambda row: (row["minutes"] is None, -(row["minutes"] or 0), row["client"]["name"]))
