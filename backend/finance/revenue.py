"""The revenue dashboard's numbers (design/finance.md §6), PR F8. Read-only: nothing here writes.

**Who.** ``finance.revenue`` **and** ``clients.business_metrics`` (revenue per client is a business number, decision
33); anyone else gets 403 (``may_read``). The servers' cost and the margin also need ``servers.costs`` **and** the
cost API's own rule, ``server_costs.cost_scope`` (``servers.costs`` reads the cost of the servers the reader can see
with a server read permission; ``servers.costs`` alone reads none): when either fails ``dashboard`` builds no cost,
margin or provider value at all, so the answer has no such field (not hidden in the browser: margin minus revenue
would give the cost, §6.2). The costs added are those of the servers ``cost_scope`` gives, no other (no server label
is shown, only clients and providers).

**The window.** Without ``period``: the last 12 closed Cairo months, oldest first (the current month is open and not
shown). With ``period`` (``core.periods``): revenue is that of the invoices and credit notes issued on the period's days
(the current month included when the period reaches it). Cost and margin exist only for a **complete** month (closed,
and wholly inside the period: cost is stored per month); any other month says ``complete: false`` with ``cost`` and
``margin`` null, and the cost totals leave it out. The month series holds the newest ``MAX_MONTHS`` months
(``series_truncated``); the totals are of the whole period.

**Revenue** of a client and month, per currency (§6.1, and the rule the code fixes):

- the totals of its **issued** invoices (``issued`` and ``overdue``) by the month of ``issued_on``; a **void** invoice
  is left out;
- minus its credit notes by the month **the credit note was issued** (``CreditNote.issued_on``), as a refund reduces
  the month it is made in (FQ3); a void invoice's credit notes are left out with it. A month can therefore be
  negative;
- payments, refunds and reversals never change revenue: they are cash, not invoicing. **Paid and outstanding are not
  shown apart**: payments carry no invoice link (PR F4), so nothing can say which invoice is paid (deferred until
  payments are linked to invoices; ``payments_linked`` is false).

The sums run in the database (``SUM`` of integer minor units grouped by client, currency and month): no float.

**Cost** (with ``servers.costs``): ``ServerCostMonth`` rows (PR F3) by client, month and currency; inventory servers
(no client) are the ``unassigned`` row (``client`` null), so the fleet's cost is complete. **Per provider**: the same
rows by provider, month and currency.

**Margin** (with ``servers.costs``), one per client and month, in the client's revenue currency (§6.3, the rule the
currency fixes):

- a month with revenue in two currencies has none (``several_currencies``: two currencies are never added, §9.5); a
  month with cost only (e.g. the unassigned row) has its margin in the cost's currency;
- a cost in another currency is converted with the month's **newest** ``FxRate`` from the cost's currency **to** the
  margin's currency, in that exact direction only (a rate the other way is never inverted). No such rate: the month
  says ``no_rate`` (and which currencies lack one) instead of a margin;
- the converted cost is summed exactly (``Decimal``) and **rounded once per client and month**, ``ROUND_HALF_UP`` to
  the margin currency's minor unit (costs are never negative, so a half always goes up); margin = revenue - cost,
  both integers.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal, localcontext

from django.db.models import Min, Sum
from django.db.models.functions import TruncMonth

from core.periods import MAX_MONTHS, Period, months_between, next_month
from fleet.models import Client
from rbac import services as rbac

from .exceptions import Forbidden
from .models import REVENUE, CreditNote, FxRate, Invoice, ServerCostMonth
from .server_costs import cost_scope, exponent, last_closed_month

BUSINESS = "clients.business_metrics"
COSTS = "servers.costs"
MONTHS = 12
LIVE = (Invoice.Status.ISSUED, Invoice.Status.OVERDUE)  # issued and not void
OK, NO_RATE, SEVERAL = "ok", "no_rate", "several_currencies"


def may_read(user):
    """The servers whose cost the reader sees: ``cost_scope``'s ``(key, servers)`` when they hold ``servers.costs``
    and pass the cost API's rule, else ``None`` (no cost, margin or provider field). Without ``finance.revenue`` or
    ``clients.business_metrics``: ``Forbidden``."""
    held = rbac.effective_permissions(user)
    if REVENUE not in held or BUSINESS not in held:
        raise Forbidden(f"The revenue dashboard needs the {REVENUE} and {BUSINESS} permissions.", "permission_denied")
    if COSTS not in held:
        return None
    return cost_scope(user)


def shift(month: date, count: int) -> date:
    index = month.year * 12 + month.month - 1 + count
    return date(index // 12, index % 12 + 1, 1)


def window(today_last_closed: date | None = None) -> list[date]:
    last = today_last_closed or last_closed_month()
    return [shift(last, offset) for offset in range(-(MONTHS - 1), 1)]


@dataclass
class Totals:
    """``{(owner, month): {currency: minor}}``: owner is a client id, or None (unassigned) / a provider name."""

    rows: dict

    @classmethod
    def empty(cls) -> Totals:
        return cls(defaultdict(lambda: defaultdict(int)))

    def add(self, owner, month: date, currency: str, amount: int) -> None:
        self.rows[(owner, month)][currency] += amount

    def get(self, owner, month: date) -> dict[str, int]:
        return dict(self.rows.get((owner, month), {}))

    def owners(self) -> set:
        return {owner for owner, _month in self.rows}


def earliest_day(user, scope) -> date | None:
    """The first day ``lifetime`` has something to show: an issued invoice, a credit note or (with a cost scope) a
    month of cost."""
    found = [
        Invoice.objects.for_user(user, REVENUE).filter(status__in=LIVE).aggregate(day=Min("issued_on"))["day"],
        CreditNote.objects.for_user(user, REVENUE)
        .filter(invoice__status__in=LIVE)
        .aggregate(day=Min("issued_on"))["day"],
    ]
    if scope is not None:
        key, servers = scope
        rows = ServerCostMonth.objects.for_user(user, key).filter(server__in=servers)
        found.append(rows.aggregate(day=Min("month"))["day"])
    return min((day for day in found if day is not None), default=None)


def revenue_totals(user, months: list[date], days: tuple[date, date] | None = None) -> Totals:
    """Issued invoices minus credit notes, per client, month (of issue) and currency, summed in the database. ``days``
    (first and last, both included) narrows the whole months to the days of a period."""
    first, last = days or (months[0], shift(months[-1], 1) - timedelta(days=1))
    start, end = first, last + timedelta(days=1)
    totals = Totals.empty()
    invoices = (
        Invoice.objects.for_user(user, REVENUE)
        .filter(status__in=LIVE, issued_on__gte=start, issued_on__lt=end)
        .annotate(issue_month=TruncMonth("issued_on"))
        .values("client_id", "currency", "issue_month")
        .annotate(total=Sum("total_minor"))
        .order_by()
    )
    for row in invoices:
        totals.add(row["client_id"], row["issue_month"], row["currency"], row["total"])
    credits = (
        CreditNote.objects.for_user(user, REVENUE)
        .filter(invoice__status__in=LIVE, issued_on__gte=start, issued_on__lt=end)
        .annotate(issue_month=TruncMonth("issued_on"))
        .values("invoice__client_id", "currency", "issue_month")
        .annotate(total=Sum("amount_minor"))
        .order_by()
    )
    for row in credits:
        totals.add(row["invoice__client_id"], row["issue_month"], row["currency"], -row["total"])
    return totals


def cost_totals(user, scope, months: list[date], by: str) -> Totals:
    """``ServerCostMonth`` of the servers in ``scope`` (``cost_scope``'s ``(key, servers)``) per ``by`` (``client_id``
    or ``provider``), month and currency, summed in the database."""
    key, servers = scope
    totals = Totals.empty()
    if not months:
        return totals
    rows = (
        ServerCostMonth.objects.for_user(user, key)
        .filter(month__gte=months[0], month__lte=months[-1], server__in=servers)
        .values(by, "month", "currency")
        .annotate(total=Sum("amount_minor"))
        .order_by()
    )
    for row in rows:
        totals.add(row[by], row["month"], row["currency"], row["total"])
    return totals


def rates(user, months: list[date]) -> dict[tuple[date, str, str], Decimal]:
    """The newest rate of each (month, from, to) in the window."""
    found: dict[tuple[date, str, str], Decimal] = {}
    rows = (
        FxRate.objects.for_user(user, REVENUE)
        .filter(month__gte=months[0], month__lte=months[-1])
        .order_by("created_at", "id")
        .values_list("month", "from_currency", "to_currency", "rate")
    )
    for month, source, target, value in rows:
        found[(month, source, target)] = value  # later rows win
    return found


def _converted(amount: int, currency: str, target: str, factor: Decimal) -> Decimal:
    """``amount`` minor units of ``currency`` in minor units of ``target``, exact (not rounded)."""
    return Decimal(amount) * factor * Decimal(10) ** (exponent(target) - exponent(currency))


def margin(month: date, revenue: dict[str, int], cost: dict[str, int], known: dict) -> dict | None:
    """The month's margin (module docstring): ``ok`` with the amount, ``no_rate`` or ``several_currencies``."""
    if not revenue and not cost:
        return None
    if len(revenue) > 1 or (not revenue and len(cost) > 1):
        return {"state": SEVERAL}
    target = next(iter(revenue)) if revenue else next(iter(cost))
    same = cost.get(target, 0)
    missing = sorted(currency for currency in cost if currency != target and (month, currency, target) not in known)
    if missing:
        return {"state": NO_RATE, "currency": target, "missing": missing}
    converted = 0
    others = {currency: amount for currency, amount in cost.items() if currency != target}
    if others:
        with localcontext() as context:
            context.prec = 60  # exact for any bigint amount times a 10-digit rate
            exact = sum(
                (
                    Decimal(amount)
                    * known[(month, currency, target)]
                    * Decimal(10) ** (exponent(target) - exponent(currency))
                    for currency, amount in others.items()
                ),
                Decimal(0),
            )
            converted = int(exact.quantize(Decimal(1), rounding=ROUND_HALF_UP))
    cost_in_target = same + converted
    return {
        "state": OK,
        "currency": target,
        "amount_minor": revenue.get(target, 0) - cost_in_target,
        "cost_minor": cost_in_target,
        "converted": bool(others),
    }


def _amounts(values: dict[str, int]) -> list[dict]:
    return [
        {"currency": currency, "amount_minor": amount, "exponent": exponent(currency)}
        for currency, amount in sorted(values.items())
    ]


def _sum(rows: list[dict[str, int]]) -> dict[str, int]:
    total: dict[str, int] = defaultdict(int)
    for row in rows:
        for currency, amount in row.items():
            total[currency] += amount
    return dict(total)


def dashboard(user, *, last_closed: date | None = None, period: Period | None = None) -> dict:
    """The page's answer (``may_read`` first). Without a cost scope (``may_read``) no key named cost, margin or
    provider is built anywhere in it."""
    scope = may_read(user)
    costs = scope is not None
    if period is None:
        months = whole = window(last_closed)
        days = None
    else:
        closed = last_closed or last_closed_month()
        first = period.since(earliest_day(user, scope))
        days = (first, period.last)
        months = months_between(first, period.last)
        # a month of cost is counted whole or not at all; lifetime's first month starts at the first thing held
        whole = [
            m
            for m in months
            if m <= closed
            and (period.first is None or m >= period.first)
            and next_month(m) - timedelta(days=1) <= period.last
        ]
    complete = set(whole)
    shown = months[-MAX_MONTHS:]
    revenue = revenue_totals(user, months, days)
    cost = cost_totals(user, scope, whole, "client_id") if costs else Totals.empty()
    known = rates(user, whole) if costs and whole else {}
    owners = revenue.owners() | cost.owners()
    names = {
        client["pk"]: client["name"]
        # guard: unscoped-ok: the names of the clients whose totals the reader may see (finance.revenue, scope all)
        for client in Client.objects.filter(pk__in=[o for o in owners if o is not None]).values("pk", "name")
    }
    rows = []
    for owner in sorted(owners, key=lambda o: (o is None, names.get(o, "").casefold(), str(o))):
        cells = []
        for month in shown:
            cell: dict = {"month": f"{month:%Y-%m}", "revenue": _amounts(revenue.get(owner, month))}
            if period is not None:
                cell["complete"] = month in complete
            if costs and month in complete:
                cell["cost"] = _amounts(cost.get(owner, month))
                cell["margin"] = margin(month, revenue.get(owner, month), cost.get(owner, month), known)
            elif costs:
                cell["cost"] = cell["margin"] = None
            cells.append(cell)
        row: dict = {
            "client": {"id": str(owner), "name": names.get(owner, "")} if owner is not None else None,
            "months": cells,
            "revenue_total": _amounts(_sum([revenue.get(owner, m) for m in months])),
        }
        if costs:
            row["cost_total"] = _amounts(_sum([cost.get(owner, m) for m in months]))
        rows.append(row)
    fleet: dict = {
        "revenue": [
            {"month": f"{m:%Y-%m}", "amounts": _amounts(_sum([revenue.get(o, m) for o in owners]))} for m in shown
        ]
    }
    answer: dict = {
        "months": [f"{m:%Y-%m}" for m in shown],
        "columns": ["revenue", "cost", "margin"] if costs else ["revenue"],
        "payments_linked": False,  # paid / outstanding: not available until payments are linked to invoices
        "clients": rows,
        "fleet": fleet,
    }
    if costs:
        fleet["cost"] = [
            {"month": f"{m:%Y-%m}", "amounts": _amounts(_sum([cost.get(o, m) for o in owners]))}
            for m in shown
            if m in complete
        ]
        providers = cost_totals(user, scope, whole, "provider")
        answer["providers"] = [
            {
                "provider": provider or "",
                "months": [
                    {"month": f"{m:%Y-%m}", "amounts": _amounts(providers.get(provider, m))}
                    for m in shown
                    if m in complete
                ],
                "total": _amounts(_sum([providers.get(provider, m) for m in months])),
            }
            for provider in sorted(providers.owners(), key=lambda p: (p or "").casefold())
        ]
    if period is not None:
        answer["period"] = period.data(days[0])
        answer["series_truncated"] = len(shown) < len(months)
    return answer
