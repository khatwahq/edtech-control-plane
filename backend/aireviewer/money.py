"""The Money tab of the Khatwa AI screen (decision 57): what clients pay for the AI service and what it costs us.

**Money** is whole millionths of a US dollar (``*_micro``); no float and no exchange rate anywhere. **Unknown is
null, never 0**: a row whose part is unknown has no sum, and the totals add what is known and name what is missing in
``incomplete`` (the codes below), so a missing figure is never hidden.

**Revenue** = the plan's price accrued by day (price / days of that calendar month, by the plan in force that day) +
the extra requests approved in the period (by the Cairo day of the decision). A month still running therefore shows
part of the fee, a finished month exactly the whole of it. Days before a client's first plan earn nothing; a client
with no plan at all has an unknown plan revenue: the total revenue is then that of the others, and the total profit and
margin are null, because that client's costs are in and its fee is not.

**Cost** = the providers' cost as the service reports it + the service's own server, accrued by day like a plan and
split by the minutes used. If the server's cost is unknown for any day of the period it is unknown for the period.
Usage of tenants linked to no client is a real cost without a payer: it has its own row (``unlinked``), is in the
totals and leaves their profit known.

The Azure figure is the service's **estimate** (a fixed price per hour of audio), not Azure's invoice, and what the
connection test costs is not in the report. An attempt charged before the service kept the parts is ``unsplit``: its
cost is known and nobody can say which provider it went to, so ``azure_micro`` and ``llm_micro`` are null for that
client while its cost, profit and margin are not.

The first part is arithmetic on whole numbers and days, and needs no database."""

from __future__ import annotations

from calendar import monthrange
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta

from django.db import connection, transaction
from django.db.models import Min
from django.utils import timezone

from accounts import services as accounts
from audit import services as audit
from core.periods import EARLIEST, Period, month_of, next_month
from rbac import services as rbac

from . import client as service
from . import services
from .exceptions import Conflict, Forbidden, Invalid
from .models import COSTS, MANAGE, VIEW, AiPlan, AiSettings, AiTenant, AiUsageMonth

DEFAULT_BREAK_EVEN_MS = 15_000 * services.MS_PER_MINUTE  # until someone types another
MICRO_PER_CENT = 10_000
# what is offered until a row of the settings says otherwise
STANDARD_PRICE_MICRO = 400_000_000  # $400 a month
STANDARD_MINUTES = 20_000
DEFAULT_PACK_PRICE_MICRO = 30_000_000  # $30
DEFAULT_PACK_MINUTES = 1_000
SETTINGS_LOCK = 734_571  # pg advisory lock: one change of the settings at a time (the table may hold no row to lock)

# why a total is not the whole story
COSTS_UNAVAILABLE = "costs_unavailable"  # the service is older than its cost report
NO_PLAN = "no_plan"  # a client without a recorded plan: its plan revenue is in no total, and the total profit is null
SERVER_COST_UNKNOWN = "server_cost_unknown"  # for at least one day of the period
SPLIT_UNKNOWN = "provider_split_unknown"  # a cost with no provider named: in the cost, not in azure or llm
UNLINKED_USAGE = "unlinked_usage"  # usage or requests of a tenant linked to no client: in the totals, in no client
UNDATED_REQUEST = "undated_request"  # an approved, priced request without a decision day: in no period


# --- arithmetic: no database ----------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Step:
    """A value from ``starts_on`` until the next step's day. Of one day's steps the highest version counts."""

    starts_on: date
    version: int
    value: int | None


def divide(numerator: int, denominator: int) -> int:
    """Rounded once, half away from zero (ROUND_HALF_UP), in whole numbers. ``denominator`` > 0."""
    half_up = (2 * abs(numerator) + denominator) // (2 * denominator)
    return half_up if numerator >= 0 else -half_up


def in_force(steps: Iterable, day: date):
    """Of steps (or records: anything with ``starts_on`` and ``version``) the one that counts on ``day``, or None."""
    begun = [step for step in steps if step.starts_on <= day]
    return max(begun, key=lambda step: (step.starts_on, step.version), default=None)


def accrue(steps: Iterable[Step], first: date, last: date) -> tuple[int, int]:
    """What monthly values earn over ``first``..``last`` (both included), a day being 1 / the days of its calendar
    month; and how many of the days had no known value. Rounded once per calendar month, whatever changed inside it."""
    by_day = {step.starts_on: step for step in sorted(steps, key=lambda s: (s.starts_on, s.version))}
    ordered = list(by_day.values())
    numerators: dict[date, int] = {}
    known_days = 0
    for index, step in enumerate(ordered):
        if step.value is None:
            continue
        day = max(step.starts_on, first)
        end = last if index + 1 == len(ordered) else min(last, ordered[index + 1].starts_on - timedelta(days=1))
        while day <= end:
            month = month_of(day)
            until = min(end, next_month(month) - timedelta(days=1))
            days = (until - day).days + 1
            numerators[month] = numerators.get(month, 0) + step.value * days
            known_days += days
            day = until + timedelta(days=1)
    amount = sum(divide(total, monthrange(m.year, m.month)[1]) for m, total in numerators.items())
    return amount, (last - first).days + 1 - known_days


def split(total: int, weights: list[int]) -> list[int]:
    """``total`` in whole parts by weight that add up exactly to it (largest remainder; a tie goes to the earlier).
    With no weight at all nothing is given out: zeros."""
    whole = sum(weights)
    if whole == 0:
        return [0] * len(weights)
    parts = [total * weight // whole for weight in weights]
    by_remainder = sorted(range(len(weights)), key=lambda i: (-(total * weights[i] % whole), i))
    for index in by_remainder[: total - sum(parts)]:
        parts[index] += 1
    return parts


def margin_bp(profit: int | None, revenue: int | None) -> int | None:
    return None if profit is None or not revenue else divide(profit * 10_000, revenue)


def known_total(values: list[int | None]) -> int | None:
    """The sum of the known values; null when there are values and none is known."""
    known = [value for value in values if value is not None]
    return sum(known) if known or not values else None


def _less(revenue: int | None, cost: int | None) -> int | None:
    return None if revenue is None or cost is None else revenue - cost


def money_row(plan: int | None, packs: int, costs: list | None, server: int | None) -> dict:
    """One client's figures. ``costs``: its rows of the service's report (none: it used nothing), or None when the
    service gives no report. ``llm_micro`` is every feedback cost, so azure + llm + unsplit = provider always holds."""
    row = {
        "plan_revenue_micro": plan,
        "packs_revenue_micro": packs,
        "revenue_micro": None if plan is None else plan + packs,
        **dict.fromkeys(("azure_micro", "llm_micro", "provider_micro", "unsplit_micro", "server_micro", "cost_micro")),
        "llm": {f"{name}_micro": None for name in service.FEEDBACK_IDS},
        "used_ms": None,
        "assessments": None,
    }
    if costs is not None:
        provider = sum(cost.cost_micro_usd for cost in costs)
        unsplit = sum(cost.unsplit_micro_usd for cost in costs)
        row.update(
            provider_micro=provider,
            unsplit_micro=unsplit,
            server_micro=server,
            cost_micro=None if server is None else provider + server,
            used_ms=sum(cost.billed_ms for cost in costs),
            assessments=sum(cost.attempts for cost in costs),
        )
        if not unsplit:
            row["azure_micro"] = sum(cost.speech_micro_usd for cost in costs)
            row["llm_micro"] = sum(sum(cost.feedback.values()) for cost in costs)
            row["llm"] = {
                f"{name}_micro": sum(cost.feedback.get(name, 0) for cost in costs) for name in service.FEEDBACK_IDS
            }
    row["profit_micro"] = _less(row["revenue_micro"], row["cost_micro"])
    row["margin_bp"] = margin_bp(row["profit_micro"], row["revenue_micro"])
    return row


def money_totals(rows: list[dict], *, costs_available: bool, server: int | None, plans_known: bool) -> dict:
    """The rows added up, each column over the rows that know it. ``server``: the whole server cost of the period,
    also when no minute was used and so no row carries it (``server_unassigned_micro``). ``plans_known``: every
    client has a recorded plan; else the total has costs whose revenue nobody knows, and no profit."""

    def column(name: str) -> int | None:
        return known_total([row[name] for row in rows])

    plan, packs = column("plan_revenue_micro"), column("packs_revenue_micro")
    total = {
        "plan_revenue_micro": plan,
        "packs_revenue_micro": packs,
        "revenue_micro": None if plan is None else plan + packs,
    }
    for name in ("azure_micro", "llm_micro", "provider_micro", "unsplit_micro", "used_ms", "assessments"):
        total[name] = column(name) if costs_available else None
    total["llm"] = {
        f"{name}_micro": known_total([row["llm"][f"{name}_micro"] for row in rows]) if costs_available else None
        for name in service.FEEDBACK_IDS
    }
    known = costs_available and server is not None
    total["server_micro"] = server if known else None
    total["server_unassigned_micro"] = server - sum(row["server_micro"] for row in rows) if known else None
    total["cost_micro"] = total["provider_micro"] + server if known else None
    total["profit_micro"] = _less(total["revenue_micro"], total["cost_micro"]) if plans_known else None
    total["margin_bp"] = margin_bp(total["profit_micro"], total["revenue_micro"])
    return total


def recordings(costs: list | None, totals: dict) -> dict | None:
    """The teachers' recordings, which the totals hold and no assessment does: how many, their time and their cost with
    their share of the server, by time, as a client's. None when the service gives no report; ``cost_micro`` is null
    while the server cost is unknown."""
    if costs is None:
        return None
    used_ms, cost = sum(row.references_billed_ms for row in costs), sum(row.references_cost_micro_usd for row in costs)
    server = totals["server_micro"]
    if server is not None and used_ms:
        cost += divide(server * used_ms, totals["used_ms"])
    return {
        "count": sum(row.references for row in costs),
        "used_ms": used_ms,
        "cost_micro": None if server is None else cost,
    }


def gpu_readiness(used_ms: int | None, break_even_month_ms: int, first: date, last: date) -> dict:
    """Minutes used against the minutes at which a GPU of our own would break even. That number is for a month, so it
    is accrued over the period like a plan's price: a whole month is compared with all of it, 7 days of a 28-day month
    with a quarter, a month still running with its days so far, a year with the sum of its months. ``break_even_ms``
    is the figure compared; ``break_even_month_ms`` the monthly one it comes from (in force on the last day)."""
    scaled, _ = accrue([Step(first, 1, break_even_month_ms)], first, last)
    return {
        "used_ms": used_ms,
        "break_even_ms": scaled,
        "break_even_month_ms": break_even_month_ms,
        "reached": None if used_ms is None else used_ms >= scaled,
    }


# --- the report -----------------------------------------------------------------------------------------------------


def _require_reader(actor, *keys: str) -> None:
    """``aireviewer.view`` and one of ``keys``."""
    held = rbac.effective_permissions(actor)
    if VIEW not in held or not any(key in held for key in keys):
        raise Forbidden("You do not have permission to do this.", "permission_denied")


def may_read(actor) -> None:
    _require_reader(actor, COSTS)


def _cost_rows(first: date | None, last: date) -> list[service.TenantCost] | None:
    try:
        return service.cost_report(first, last)
    except service.ServiceError as exc:
        # guard: not-a-secret: compares an error code to a fixed literal
        if exc.code == service.NOT_FOUND:
            return None  # an older service: it has no such report
        raise services._failed(exc) from None


def report(actor, period: Period) -> dict:
    """Every client that is set up or has a plan, archived ones too. Two calls to the service, however many clients
    and however long the period."""
    may_read(actor)
    services._require_enabled()
    plans: dict = {}
    clients: dict = {}
    for plan in AiPlan.objects.for_user(actor, COSTS).select_related("client"):
        plans.setdefault(plan.client_id, []).append(Step(plan.starts_on, plan.version, plan.price_micro))
        clients[plan.client_id] = plan.client
    client_of = {}
    for link in AiTenant.objects.for_user(actor, VIEW).select_related("client"):
        client_of[link.remote_id] = link.client_id
        clients[link.client_id] = link.client
    settings = list(AiSettings.objects.for_user(actor, COSTS))
    with services._reading():
        approved = service.list_extra_requests("approved")
    costs = _cost_rows(period.first, period.last)

    dated = [(row, timezone.localdate(row.decided_at)) for row in approved if row.decided_at]
    recorded = AiUsageMonth.objects.for_user(actor, VIEW).aggregate(first=Min("period_start"))["first"]
    starts = [step.starts_on for steps in plans.values() for step in steps] + [day for _, day in dated]
    starts += [row.starts_on for row in settings if row.server_month_micro]  # the server was paid for before any client
    first = period.since(min([*starts, *([recorded] if recorded else [])], default=None))
    last = period.last

    # by client id; None: the tenants linked to no client
    packs: dict = {}
    for row, day in dated:
        if row.price_minor and first <= day <= last:
            payer = client_of.get(row.tenant_id)
            packs[payer] = packs.get(payer, 0) + row.price_minor * MICRO_PER_CENT
    used: dict = {}
    for cost in costs or []:
        if cost.attempts or cost.billed_ms or cost.cost_micro_usd:
            used.setdefault(client_of.get(cost.tenant_id), []).append(cost)

    ids = sorted(clients, key=lambda pk: (clients[pk].name, str(pk)))
    if None in packs or None in used:
        ids.append(None)
    server, unknown_days = accrue(
        [Step(row.starts_on, row.version, row.server_month_micro) for row in settings], first, last
    )
    if unknown_days:
        server = None
    minutes = [sum(cost.billed_ms for cost in used.get(pk, [])) for pk in ids]
    shares = [None] * len(ids) if server is None else split(server, minutes)
    rows = {
        pk: money_row(
            accrue(plans[pk], first, last)[0] if pk in plans else None,
            packs.get(pk, 0),
            None if costs is None else used.get(pk, []),
            share,
        )
        for pk, share in zip(ids, shares, strict=True)
    }
    plans_known = all(pk in plans for pk in clients)
    totals = money_totals(
        list(rows.values()), costs_available=costs is not None, server=server, plans_known=plans_known
    )
    reasons = {
        COSTS_UNAVAILABLE: costs is None,
        NO_PLAN: not plans_known,
        SERVER_COST_UNKNOWN: server is None,
        SPLIT_UNKNOWN: bool(totals["unsplit_micro"]),
        UNLINKED_USAGE: None in rows,
        UNDATED_REQUEST: any(row.price_minor and row.decided_at is None for row in approved),
    }
    used_ms, assessments, taught = totals["used_ms"], totals["assessments"], recordings(costs, totals)
    # an average is of the assessments alone: the teachers' recordings are taken off first
    cost = _less(totals["cost_micro"], taught["cost_micro"] if taught else None)
    current = in_force(settings, last)
    return {
        "period": period.data(first),
        "costs_available": costs is not None,
        "clients": [(clients[pk], rows[pk]) for pk in ids if pk is not None],
        "unlinked": rows.get(None),
        "totals": totals,
        "incomplete": [reason for reason, applies in reasons.items() if applies],
        "cost_per_assessment_micro": divide(cost, assessments) if assessments and cost is not None else None,
        "seconds_per_assessment": divide(used_ms - taught["used_ms"], 1000 * assessments) if assessments else None,
        "teacher_recordings": taught,
        "gpu": gpu_readiness(used_ms, current.break_even_ms if current else DEFAULT_BREAK_EVEN_MS, first, last),
    }


# --- the settings ---------------------------------------------------------------------------------------------------


@audit.refusals("aireviewer.settings_changed", target_type="ai_settings")
def may_change_settings(actor, *, request=None) -> None:
    services._require(actor, MANAGE)


@dataclass(frozen=True)
class Offer:
    """What a new standard plan and a new pack start from. A client's own plan and packs keep their own numbers."""

    standard_price_micro: int
    standard_pool_ms: int
    default_pack_price_micro: int
    default_pack_ms: int

    def is_standard(self, plan: AiPlan) -> bool | None:
        """Whether a standard plan's own numbers are this offer's; None for a custom plan."""
        if plan.kind != AiPlan.Kind.STANDARD:
            return None
        return (plan.price_micro, plan.pool_ms) == (self.standard_price_micro, self.standard_pool_ms)


def offer_on(rows: Iterable[AiSettings], day: date) -> Offer:
    """Each value from the last row, in force by ``day``, that says it; a row with null does not. With none, the
    constants."""
    rows = list(rows)

    def value(name: str, otherwise: int) -> int:
        row = in_force([row for row in rows if getattr(row, name) is not None], day)
        return getattr(row, name) if row else otherwise

    return Offer(
        standard_price_micro=value("standard_price_micro", STANDARD_PRICE_MICRO),
        standard_pool_ms=value("standard_pool_ms", STANDARD_MINUTES * services.MS_PER_MINUTE),
        default_pack_price_micro=value("default_pack_price_micro", DEFAULT_PACK_PRICE_MICRO),
        default_pack_ms=value("default_pack_ms", DEFAULT_PACK_MINUTES * services.MS_PER_MINUTE),
    )


def _settings_data(rows: list[AiSettings], day: date) -> dict:
    """The values in force on ``day``; ``version`` is of the whole list (0: none yet)."""
    row = in_force(rows, day)
    offer = offer_on(rows, day)
    return {
        "break_even_minutes": (row.break_even_ms if row else DEFAULT_BREAK_EVEN_MS) // services.MS_PER_MINUTE,
        "server_month_micro": row.server_month_micro if row else None,
        "standard_price_micro": offer.standard_price_micro,
        "standard_minutes": offer.standard_pool_ms // services.MS_PER_MINUTE,
        "default_pack_price_micro": offer.default_pack_price_micro,
        "default_pack_minutes": offer.default_pack_ms // services.MS_PER_MINUTE,
        "starts_on": row.starts_on if row else None,
        "version": max((r.version for r in rows), default=0),
    }


def read_settings(actor) -> dict:
    """For who may see costs, and for who may change these numbers (whoever types a cost sees it)."""
    _require_reader(actor, COSTS, MANAGE)
    key = COSTS if COSTS in rbac.effective_permissions(actor) else MANAGE
    return _settings_data(list(AiSettings.objects.for_user(actor, key)), timezone.localdate())


@audit.refusals("aireviewer.settings_changed", target_type="ai_settings")
def change_settings(actor, *, version: int, values: dict, starts_on: date | None = None, request=None) -> dict:
    """A new row from ``starts_on`` (today unless given) until the next row's day; what is not given stays as it was
    on that day (an offer value is left null, so it counts until the next row that says it). Earlier rows stay, and no
    client's plan or pack changes. Returns the values in force today."""
    services._require(actor, MANAGE)
    services._require_enabled()
    if not values:
        raise Invalid("Nothing to change.", "nothing_to_change")
    today = timezone.localdate()
    starts_on = starts_on or today
    if not EARLIEST <= starts_on <= today:
        raise Invalid("The first day is not after today, nor before 2000.", "invalid_starts_on")
    with transaction.atomic():
        rbac.require_session(actor, request)
        # guard: unscoped-ok: an advisory lock, no rows read
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(%s)", [SETTINGS_LOCK])
        rows = list(AiSettings.objects.for_user(actor, MANAGE))
        if version != max((row.version for row in rows), default=0):
            raise Conflict("Changed by someone else meanwhile: reload, review and save again.", "stale_version")
        accounts.require_step_up(getattr(request, "staff_session", None), services.TENANT_PURPOSE)
        before = in_force(rows, starts_on)
        fields = {
            "break_even_ms": before.break_even_ms if before else DEFAULT_BREAK_EVEN_MS,
            "server_month_micro": before.server_month_micro if before else None,
        }
        if "break_even_minutes" in values:
            fields["break_even_ms"] = values["break_even_minutes"] * services.MS_PER_MINUTE
        if "server_month_micro" in values:
            fields["server_month_micro"] = values["server_month_micro"]
        for name in ("standard_price_micro", "default_pack_price_micro"):
            fields[name] = values.get(name)
        for name, minutes in (("standard_pool_ms", "standard_minutes"), ("default_pack_ms", "default_pack_minutes")):
            fields[name] = values[minutes] * services.MS_PER_MINUTE if minutes in values else None
        row = AiSettings.objects.create(version=version + 1, starts_on=starts_on, created_by=actor, **fields)
        audit.record(
            "aireviewer.settings_changed",
            actor=actor,
            target_type="ai_settings",
            target_id=row.pk,
            request=request,
            details={"version": row.version, "starts_on": starts_on.isoformat(), "changed": sorted(values)},
        )
    return _settings_data([*rows, row], today)
