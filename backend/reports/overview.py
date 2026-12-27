"""Reports, Overview (docs/design/reports.md §6, Screen 75): the first page of the section. It computes little of its
own: the figures are those of the other reports, so that a card and the page behind it never disagree.

The reader holds ``clients.business_metrics`` at scope all. Every other block keeps the permission of its own page, and
without it is ``{"hidden": true}``; a line of ``attention`` or ``week`` that needs one is then simply not there, and
``hidden`` names what was left out."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta

from django.utils import timezone
from rest_framework import status
from rest_framework.exceptions import APIException

from aireviewer import services as ai
from core.periods import Period, compared_with, last_months, next_month
from expenses import services as expenses
from finance import services as finance
from fleet.models import IN_SERVICE, Client, Server
from monitoring import services as monitoring
from notifications import services as alerts
from notifications.models import ALERT_READERS, Subject
from rbac import services as rbac

from . import health, khatwa_ai, money, operations, sales

SERIES, SERIES_MAX = 6, 24
WEEKS, WEEK = 8, 7
TOP_CLIENTS, TOP_SHARE = 5, 3
NAMED = 5  # rows named in one line of ``attention`` or ``week``
RECURRING = "revenue_share"
HIDDEN = {"hidden": True}


def _may(check, user):
    """What ``check`` gives, or ``None`` when it refuses with a 403; any other error is an error."""
    try:
        return check(user) or True
    except APIException as exc:
        if exc.status_code != status.HTTP_403_FORBIDDEN:
            raise
        return None


def report(user, period: Period, client: Client | None = None) -> dict:
    today = finance.cairo_today()
    day = min(period.last, today)
    held = rbac.effective_permissions(user)
    reads_money = _may(expenses.may_read_profit_and_loss, user)
    reads_ai = _may(ai.may_read_money, user)
    reads_health = held.get("finance.view") == "all"
    first = period.first
    if first is None:
        first = period.since(finance.first_money_day(user) if reads_money else None)
    before = compared_with(period)
    months = last_months(first, day, SERIES)[-SERIES_MAX:]

    # guard: unscoped-ok: every client's name, for a reader of every client's numbers
    clients = Client.objects.exclude(status=Client.Status.ARCHIVED).order_by("name", "pk")
    if client is not None:
        clients = clients.filter(pk=client.pk)
    clients = list(clients)
    start = min(day - timedelta(days=WEEK * WEEKS), before.last if before else day, today - timedelta(days=WEEK))
    reports = monitoring.daily_reports(user, [row.pk for row in clients], start - timedelta(days=WEEK), today)

    figures = money.report(user, reads_money, period, client) if reads_money else None
    sick = health.report(user, Period("custom", today, today), client) if reads_health else None
    hidden = [name for name, ok in (("money", reads_money), ("client_health", reads_health)) if not ok]
    backups = _backups(user, held, client)
    if backups is None:
        hidden.append("backups")
    return {
        "period": period.data(first),
        "compared_with": before.data(before.first) if before else None,
        "client": {"id": str(client.pk), "name": client.name} if client else None,
        "clients": _clients(clients, reports, months, day, today),
        "students": _students(reports, clients, day, before),
        "money": _money(figures) if figures else HIDDEN,
        "khatwa_ai": _khatwa_ai(user, Period(period.name, first, period.last), client) if reads_ai else HIDDEN,
        "attention": {"as_of": today.isoformat(), "hidden": hidden, **_attention(figures, sick, backups)},
        "week": _week(user, clients, reports, reads_money, today, client),
    }


def _name(row: Client) -> dict:
    return {"id": str(row.pk), "name": row.name}


def _clients(clients: list, reports: dict, months: list[date], day: date, today: date) -> dict:
    """The clients there are now, and how many of them there were at each month's end. An archived one is in no month:
    the panel does not keep the day a client left."""
    since = [timezone.localtime(row.created_at).date() for row in clients]
    ends = [min(next_month(month) - timedelta(days=1), day) for month in months]
    return {
        "count": len(clients),
        "reported_today": sum(today in reports.get(row.pk, {}) for row in clients),
        "by_month": [
            {"month": f"{month:%Y-%m}", "clients": sum(start <= end for start in since)}
            for month, end in zip(months, ends, strict=True)
        ],
    }


def _active(reports: dict, clients: list, day: date) -> dict:
    """``{client id: its newest report of the week ending with the day}``."""
    found = {row.pk: monitoring.newest_report(reports.get(row.pk, {}), day) for row in clients}
    return {pk: row for pk, row in found.items() if row}


def _students(reports: dict, clients: list, day: date, before: Period | None) -> dict:
    now, then = _active(reports, clients, day), _active(reports, clients, before.last) if before else {}
    both = now.keys() & then.keys()  # a client that began to report is not growth
    current, previous = (sum(rows[pk]["active_30d"] for pk in both) for rows in (now, then))
    weeks = [day - timedelta(days=WEEK * back) for back in reversed(range(WEEKS))]
    return {
        "active_30d": _total(now, "active_30d"),
        "active_7d": _total(now, "active_7d"),
        "students": _total(now, "students_total"),
        "measured": len(now),
        "clients": len(clients),
        "change": {
            "clients": len(both),
            "count": current - previous if both else None,
            "change_bp": money.change_bp(current, previous) if both else None,
        },
        "by_week": [
            {
                "day": end.isoformat(),
                "active_30d": _total(rows, "active_30d"),
                "active_7d": _total(rows, "active_7d"),
                "measured": len(rows),
            }
            for end in weeks
            for rows in [_active(reports, clients, end)]
        ],
    }


def _total(rows: dict, name: str) -> int | None:
    return sum(row[name] for row in rows.values()) if rows else None


def _money(figures: dict) -> dict:
    """The Money page's own numbers, in the shape of this page."""
    profit = {row["month"]: row for row in figures["profit"]["by_month"] or []}
    kinds = {kind: sum(row[kind]["amount_minor"] for row in figures["by_kind"]) for kind in finance.INCOME_KINDS}
    rows = figures["by_client"]
    paid = [row for row in rows if row["amount_minor"] > 0]
    total = sum(row["amount_minor"] for row in paid)
    top = sum(row["amount_minor"] for row in paid[:TOP_SHARE])
    cards = figures["profit"]["cards"] or {"expenses": None, "profit": None}
    return {
        "hidden": False,
        "currency": figures["currency"],
        "exponent": figures["exponent"],
        "collected": figures["collected"],
        "expenses": cards["expenses"],
        "profit": cards["profit"],
        "profit_why": figures["profit"]["why"],
        "owed": {name: figures["owed"][name] for name in ("amount_minor", "without_rate", "overdue", "latest")},
        "recurring": {"kind": RECURRING, **_last_kind(figures)},
        "by_month": [
            {
                "month": row["month"],
                "collected": row["collected"],
                "expenses_minor": profit.get(row["month"], {}).get("expenses_minor"),
                "profit_minor": profit.get(row["month"], {}).get("profit_minor"),
                "rates_missing": profit.get(row["month"], {}).get("rates_missing"),
            }
            for row in figures["by_month"]
        ],
        "by_kind": kinds,
        "by_client": {
            "rows": [
                {"client": row["client"], "amount_minor": row["amount_minor"], "share_bp": _share(row, total)}
                for row in paid[:TOP_CLIENTS]
            ],
            "others": {
                "clients": len(paid[TOP_CLIENTS:]),
                "amount_minor": sum(row["amount_minor"] for row in paid[TOP_CLIENTS:]),
            },
            "top_share_bp": round(top * 10_000 / total) if total else None,
        },
    }


def _share(row: dict, total: int) -> int | None:
    return round(row["amount_minor"] * 10_000 / total) if total else None


def _last_kind(figures: dict) -> dict:
    """What repeats, in the last month shown: the support share the clients paid."""
    last = figures["by_kind"][-1]
    return {"month": last["month"], **last[RECURRING]}


def _khatwa_ai(user, period: Period, client: Client | None) -> dict:
    found = khatwa_ai.service_money(user, period, client)
    totals = found["totals"] or {}
    names = ("revenue_micro", "cost_micro", "profit_micro", "margin_bp")
    return {
        "hidden": False,
        **{name: found[name] for name in ("why", "currency", "exponent", "incomplete")},
        **{name: totals.get(name) for name in names},
    }


def _backups(user, held: dict, client: Client | None) -> list[dict] | None:
    """The servers with an open backup alert, or ``None`` for a reader without the servers or the alerts."""
    key = operations.server_key(user)
    if key is None or not any(name in held for name in ALERT_READERS):
        return None
    servers = Server.objects.for_user(user, key).filter(status__in=IN_SERVICE, archived_at__isnull=True)
    if client is not None:
        servers = servers.filter(client=client)
    names = dict(servers.values_list("pk", "label"))
    rows = alerts.visible_alerts(user, alerts.reader_key(user, held), held).filter(
        kind__in=monitoring.backup_alert_kinds(), subject_type=Subject.SERVER, subject_id__in=names, resolved_at=None
    )
    opened: dict = {}
    for row in rows.order_by("opened_at"):
        opened.setdefault(row.subject_id, row)
    good = monitoring.last_good_backups(user, key, list(opened))
    return [
        {
            "server": {"id": str(pk), "label": names[pk]},
            "kind": row.kind,
            "last_ok_at": good[pk].isoformat() if pk in good else None,
        }
        for pk, row in opened.items()
    ]


def _attention(figures: dict | None, sick: dict | None, backups: list | None) -> dict:
    """What needs a person **today**, whatever the period, the most urgent kind first. ``count`` is of all of them; at
    most ``NAMED`` are named."""
    rows = sick["rows"] if sick else []
    groups = {
        "losing_students": [
            {"client": row["client"], "growth_bp": row["growth_bp"]}
            for row in sorted(rows, key=lambda row: row["growth_bp"] or 0)
            if "active_fell" in row["reasons"]
        ],
        "invoice_late": figures["owed"]["latest"] if figures else [],
        "no_report": [
            {"client": row["client"], "last_report": row["last_report"]}
            for row in rows
            if "no_report" in row["reasons"]
        ],
        "backup": backups or [],
    }
    counts = {name: len(found) for name, found in groups.items()}
    if figures:
        counts["invoice_late"] = figures["owed"]["overdue"]["invoices"]
    return {
        "items": [
            {"code": code, "count": counts[code], "rows": found[:NAMED]} for code, found in groups.items() if found
        ]
    }


def _week(user, clients: list, reports: dict, reads_money, today: date, client: Client | None) -> dict:
    """What changed in the 7 days that end today, as facts: the page writes the sentences."""
    first = today - timedelta(days=WEEK - 1)
    now, then = _active(reports, clients, today), _active(reports, clients, today - timedelta(days=WEEK))
    names = {row.pk: _name(row) for row in clients}
    moved = {pk: now[pk]["active_30d"] - then[pk]["active_30d"] for pk in now.keys() & then.keys()}
    shares = [(row["active_7d"] / row["students_total"], pk) for pk, row in now.items() if row["students_total"]]
    few = [(share, pk) for share, pk in shares if share < health.FEW_ACTIVE]  # the Client health page's own limit
    total = sum(moved.values()) if moved else None
    way = 1 if (total or 0) >= 0 else -1  # who moved it most, in the direction it went
    leading = sorted(((pk, by) for pk, by in moved.items() if by * way > 0), key=lambda item: -item[1] * way)
    return {
        "from": first.isoformat(),
        "to": today.isoformat(),
        "collected": _collected(user, first, today, client) if reads_money else HIDDEN,
        "sales": sales.week(user, first, today),
        "students": {
            "change": total,
            "clients": len(moved),
            "most": [{"client": names[pk], "change": by} for pk, by in leading[:2]],
        },
        "few_active": [
            {"client": names[pk], "active_share_bp": round(share * 10_000)}
            for share, pk in sorted(few, key=lambda item: (item[0], names[item[1]]["name"].casefold()))[:NAMED]
        ],
    }


def _collected(user, first: date, last: date, client: Client | None) -> dict:
    """What came in, and from whom, the largest first."""
    rows = finance.money_in_egp(user, first, last, client.pk if client else None)
    by_client = defaultdict(list)
    for row in rows:
        by_client[row.client_id].append(row)
    # guard: unscoped-ok: the names of clients whose money the reader reads
    names = {row.pk: _name(row) for row in Client.objects.filter(pk__in=by_client)}
    found = [{"client": names[pk], **money.Amount(held).data()} for pk, held in by_client.items()]
    found.sort(key=lambda row: (-row["amount_minor"], row["client"]["name"].casefold()))
    return {"hidden": False, **money.Amount(rows).data(), "clients": len(found), "rows": found[:NAMED]}
