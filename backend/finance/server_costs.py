"""What each server cost in a closed month (design/finance.md §1.6, §9.5), PR F3.

``compute_month(month)`` turns the servers' cost history (``fleet.ServerCostChange``, written by the cost endpoint)
into ``ServerCostMonth`` rows for one **closed Cairo month**: the beat job runs it on the 2nd of the next month
(Cairo), and ``manage.py finance_cost_months --month YYYY-MM`` runs it by hand. A re-run replaces that month's rows in
one transaction (no invoice uses them yet), so running it twice gives the same rows.

The maths, per server and currency (``month_rows``, a pure function):

- a day counts from the server's creation (its Cairo date) through the day it was archived (inclusive), and only
  while a change with a cost is in force: the newest change whose ``effective_on`` is on or before the day (two
  changes on one day: the later one, by ``sequence``). A change with no amount means no cost from that day;
- each counted day carries one day's share of the monthly cost: ``amount / days in the month`` for a monthly cost,
  ``amount / 12 / days in the month`` for a yearly one (a yearly cost counts as one twelfth a month);
- the shares are added exactly (``Decimal``, with every day's share kept over one common denominator, ``12 x days in
  the month``), converted to minor units with the currency's exponent and **rounded once for the row**,
  ``ROUND_HALF_UP`` to the minor unit. No float anywhere (a guard test);
- a currency change inside the month gives one row per currency: two currencies are never added (§9.5).

The client is the server's client when the month is computed (null: inventory): the panel keeps no history of a
server's assignments yet (an owner decision to confirm; the audit log's ``servers.assigned`` events are not used as
data). Audited as ``finance.cost_months_computed`` with the month and the number of rows only, never an amount.
"""

from __future__ import annotations

import re
from calendar import monthrange
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, localcontext

from django.db import connection, transaction
from django.utils import timezone

from audit import services as audit
from fleet.models import SERVER_READERS, Server, ServerCostChange, cairo_day
from rbac import services as rbac

from .models import VIEW, ServerCostMonth

# ISO 4217 currencies whose minor unit is not the hundredth. Every other code has two decimals.
ZERO_DECIMALS = frozenset(
    {"BIF", "CLP", "DJF", "GNF", "ISK", "JPY", "KMF", "KRW", "PYG", "RWF", "UGX", "UYI", "VND", "VUV", "XAF", "XOF",
     "XPF"}
)  # fmt: skip
THREE_DECIMALS = frozenset({"BHD", "IQD", "JOD", "KWD", "LYD", "OMR", "TND"})
TWELFTHS = {"month": 12, "year": 1}  # a day's share over the common denominator 12 x days in the month
MONTH = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])$")
LOCK = 734_301  # pg advisory lock: one computation at a time (beat and the host command)


class MonthNotClosed(ValueError):
    """The month has not ended yet in Cairo: its cost is not computed."""


def exponent(currency: str) -> int:
    """The number of decimals of ``currency``'s minor unit."""
    if currency in ZERO_DECIMALS:
        return 0
    if currency in THREE_DECIMALS:
        return 3
    return 2


def parse_month(value: str) -> date:
    """``YYYY-MM`` → the month's first day; anything else is a ``ValueError``."""
    match = MONTH.match(value or "")
    if match is None:
        raise ValueError("a month is written YYYY-MM")
    return date(int(match.group(1)), int(match.group(2)), 1)


def cairo_today(now: datetime | None = None) -> date:
    return cairo_day(now or timezone.now())


def last_closed_month(now: datetime | None = None) -> date:
    """The first day of the month before the current Cairo month."""
    return (cairo_today(now).replace(day=1) - timedelta(days=1)).replace(day=1)


def is_closed(month: date, now: datetime | None = None) -> bool:
    return month < cairo_today(now).replace(day=1)


def round_once(numerator: Decimal, denominator: int) -> int:
    """``numerator / denominator`` rounded half up to an integer, once. The quotient is computed with 60 significant
    digits: a share's denominator is at most 12 x 31, so a value that is not exactly half way is far further from it
    than the precision could move it."""
    with localcontext() as context:
        context.prec = 60
        return int((numerator / Decimal(denominator)).quantize(Decimal(1), rounding=ROUND_HALF_UP))


@dataclass(frozen=True)
class Change:
    """One row of a server's cost history, as ``month_rows`` reads it."""

    sequence: int
    effective_on: date
    amount: Decimal | None
    currency: str
    period: str
    provider: str = ""
    plan: str = ""


@dataclass(frozen=True)
class MonthRow:
    currency: str
    amount_minor: int
    days_counted: int
    provider: str
    plan: str


def month_rows(month: date, changes: Iterable[Change], *, first_day: date, last_day: date | None) -> list[MonthRow]:
    """What one server cost in ``month``, one row per currency (see the module's docstring). ``first_day``: the Cairo
    day the server was created; ``last_day``: the Cairo day it was archived, or None."""
    ordered = sorted(changes, key=lambda change: change.sequence)
    days_in_month = monthrange(month.year, month.month)[1]
    totals: dict[str, dict] = {}
    for offset in range(days_in_month):
        day = month + timedelta(days=offset)
        if day < first_day or (last_day is not None and day > last_day):
            continue
        in_force = None
        for change in ordered:
            if change.effective_on <= day:
                in_force = change
        if in_force is None or in_force.amount is None:
            continue
        if in_force.period not in TWELFTHS:
            raise ValueError(f"unknown cost period {in_force.period!r}")
        total = totals.setdefault(in_force.currency, {"numerator": Decimal(0), "days": 0})
        total["numerator"] += in_force.amount.scaleb(exponent(in_force.currency)) * TWELFTHS[in_force.period]
        total["days"] += 1
        total["provider"], total["plan"] = in_force.provider, in_force.plan  # the newest change in force wins
    return [
        MonthRow(
            currency=currency,
            amount_minor=round_once(total["numerator"], 12 * days_in_month),
            days_counted=total["days"],
            provider=total["provider"],
            plan=total["plan"],
        )
        for currency, total in sorted(totals.items())
    ]


def compute_month(month: date, *, actor="system", now: datetime | None = None) -> int:
    """Computes (or re-computes) every server's cost for the closed Cairo ``month`` and replaces the month's rows, in
    one transaction. ``actor``: ``"system"`` (beat) or ``"host"`` (the host command). Returns the number of rows."""
    month = month.replace(day=1)
    if not is_closed(month, now):
        raise MonthNotClosed("the month has not ended yet (Cairo): its cost is computed once it has")
    month_end = month.replace(day=monthrange(month.year, month.month)[1])
    with transaction.atomic():
        # guard: unscoped-ok: an advisory lock, no rows read
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", [LOCK])
        histories: dict = {}
        # guard: unscoped-ok: the system job reads every server's cost history (no user is involved)
        for row in ServerCostChange.objects.filter(effective_on__lte=month_end).order_by("server_id", "sequence"):
            histories.setdefault(row.server_id, []).append(
                Change(row.sequence, row.effective_on, row.amount, row.currency, row.period, row.provider, row.plan)
            )
        # guard: unscoped-ok: the system job reads the servers that have a cost history
        servers = Server.objects.filter(pk__in=list(histories)).values("pk", "client_id", "created_at", "archived_at")
        rows = []
        for server in servers:
            archived = server["archived_at"]
            for row in month_rows(
                month,
                histories[server["pk"]],
                first_day=cairo_day(server["created_at"]),
                last_day=cairo_day(archived) if archived else None,
            ):
                rows.append(
                    ServerCostMonth(
                        server_id=server["pk"],
                        month=month,
                        client_id=server["client_id"],
                        provider=row.provider,
                        plan=row.plan,
                        amount_minor=row.amount_minor,
                        currency=row.currency,
                        days_counted=row.days_counted,
                    )
                )
        ServerCostMonth.objects.filter(month=month).delete()  # guard: unscoped-ok: the re-run replaces the month
        ServerCostMonth.objects.bulk_create(rows)
        audit.record(
            "finance.cost_months_computed",
            actor=actor,
            target_type="cost_month",
            target_id=f"{month:%Y-%m}",
            details={"month": f"{month:%Y-%m}", "rows": len(rows)},
        )
    return len(rows)


COSTS = "servers.costs"


def cost_scope(user):
    """Whose server costs ``user`` may read, the one rule of every cost read (the cost API, PR F3, and the revenue
    dashboard, PR F8): ``(key, servers)``, the permission the ``ServerCostMonth`` rows are read with and the servers
    whose cost the reader may see; ``None`` when the reader may see no server's cost.

    ``finance.view`` (scope all) reads every server's cost. ``servers.costs`` reads the cost of the servers the reader
    can see with a server read permission; ``servers.costs`` alone reads no server, as on the server pages."""
    held = rbac.effective_permissions(user)
    if VIEW in held:
        # guard: unscoped-ok: finance.view (scope all) reads every server's cost; the rows go through for_user
        return VIEW, Server.objects.all()
    if COSTS not in held:
        return None
    reader = next((key for key in SERVER_READERS if key in held), None)
    if reader is None:  # servers.costs alone reads no server, as on the server pages
        return None
    return COSTS, Server.objects.for_user(user, reader)
