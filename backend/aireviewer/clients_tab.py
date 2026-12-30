"""The Clients tab of the Khatwa AI screen (decision 57): every client's plan and usage in one read, the plan's history
and change, each client's packs, and what an approved request puts on the client's invoice.

Two rules hold everywhere in this module:

- **Prices.** What a client pays (a plan's or a pack's price) is shown to a holder of ``aireviewer.costs``, and to a
  holder of ``aireviewer.manage``, who types it. Anyone else gets null (or 403 where the answer is only prices). What
  the usage costs *us* is never shown here and stays with ``aireviewer.costs`` alone.
- **Unknown is null.** A report that failed leaves its fields null; it never becomes 0.

The writes follow ``services``: checks, then step-up and a ``started`` event, the call, then ``done`` or the refusal."""

from __future__ import annotations

import logging
import uuid
from calendar import monthrange
from dataclasses import dataclass
from datetime import UTC, date, datetime

from django.db import DatabaseError, transaction
from django.utils import timezone

from accounts import services as accounts
from audit import services as audit
from finance import services as finance
from rbac import services as rbac

from . import client as service
from . import services
from .exceptions import Conflict, Forbidden, Invalid, ServiceFailed
from .models import COSTS, MANAGE, VIEW, AiPlan, AiSettings, AiTenant
from .money import MICRO_PER_CENT, Offer, in_force, offer_on
from .services import MS_PER_MINUTE, TENANT_PURPOSE

logger = logging.getLogger(__name__)

CHARGE_SOURCE = "aireviewer.minutes_request"  # finance: one charge per (source, request id)


# --- who sees a price -----------------------------------------------------------------------------------------------


def may_see_costs(actor) -> bool:
    return COSTS in rbac.effective_permissions(actor)


def may_see_prices(actor) -> bool:
    return bool({COSTS, MANAGE} & set(rbac.effective_permissions(actor)))


def offer(actor, day: date | None = None) -> Offer:
    """The standard plan and the default pack in force on ``day`` (today unless given), for whoever may be here."""
    held = rbac.effective_permissions(actor)
    key = next((key for key in (VIEW, MANAGE) if key in held), None)
    if key is None:
        raise Forbidden("You do not have permission to do this.", "permission_denied")
    return offer_on(AiSettings.objects.for_user(actor, key), day or timezone.localdate())


# --- the service's months -------------------------------------------------------------------------------------------


def service_today() -> date:
    """The service counts its days in UTC."""
    return datetime.now(UTC).date()


def _in_month(year: int, month: int, day: int) -> date:
    return date(year, month, min(day, monthrange(year, month)[1]))


def cycle_start(today: date, cycle_day: int) -> date:
    """The first day of the cycle that contains ``today``, by the service's own rule (its cycle.py): the cycle day, or
    the last day of a month that does not have it."""
    this_month = _in_month(today.year, today.month, cycle_day)
    if today >= this_month:
        return this_month
    year, month = (today.year - 1, 12) if today.month == 1 else (today.year, today.month - 1)
    return _in_month(year, month, cycle_day)


def renews_on(start: date, cycle_day: int) -> date:
    """The first day of the cycle after the one that starts on ``start``."""
    year, month = (start.year + 1, 1) if start.month == 12 else (start.year, start.month + 1)
    return _in_month(year, month, cycle_day)


# --- usage of every client, in one call -----------------------------------------------------------------------------


@dataclass(frozen=True)
class Use:
    used_ms: int
    limit_ms: int

    @property
    def used_bp(self) -> int | None:
        return self.used_ms * 10_000 // self.limit_ms if self.limit_ms else None


def _current_use(tenants: list[service.Tenant]) -> dict[uuid.UUID, Use] | None:
    """Each tenant's use of its current cycle; None when the report could not be read. A tenant with no row has used
    nothing. The limit is counted from the pool as it is now, as the service enforces it: a row's own pool is the one
    of its last charge, which a plan change makes old."""
    if not tenants:
        return {}
    today = service_today()
    starts = {tenant.id: cycle_start(today, tenant.cycle_day) for tenant in tenants}
    try:
        report = service.usage_report(min(starts.values()), max(starts.values()))
    except service.ServiceError:
        return None
    rows = {(row.tenant_id, row.cycle_start): row for row in report}
    found = {}
    for tenant in tenants:
        row = rows.get((tenant.id, starts[tenant.id]))
        added = row.extra_ms + row.grant_ms if row else 0
        found[tenant.id] = Use(used_ms=row.billed_ms if row else 0, limit_ms=tenant.pool_ms + added)
    return found


# --- overview -------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Line:
    link: AiTenant
    plan: AiPlan | None
    tenant: service.Tenant | None  # None: the service no longer has it
    use: Use | None
    cycle_start: date | None
    renews_on: date | None
    pending: int | None


@dataclass(frozen=True)
class Overview:
    lines: list[Line]
    active: int
    used_ms: int | None
    pool_ms: int
    pending: int | None  # every pending request, as the list of requests shows them
    unlinked: int


def overview(actor) -> Overview:
    """Three calls to the service, however many clients: the tenants, one usage report, the pending requests. Only the
    first is needed; without one of the others its fields are unknown."""
    linked, unlinked = services.overview(actor)
    tenants = [tenant for _, tenant in linked if tenant is not None]
    use = _current_use(tenants)
    try:
        waiting = [row.tenant_id for row in service.list_extra_requests("pending")]
    except service.ServiceError:
        waiting = None
    started = AiPlan.objects.for_user(actor, VIEW).filter(starts_on__lte=timezone.localdate())
    newest = started.order_by("client_id", "-starts_on", "-version").distinct("client_id")
    plans = {plan.client_id: plan for plan in newest}
    today = service_today()
    lines = []
    for link, tenant in linked:
        start = cycle_start(today, tenant.cycle_day) if tenant else None
        lines.append(
            Line(
                link=link,
                plan=plans.get(link.client_id),
                tenant=tenant,
                use=use.get(tenant.id) if tenant and use is not None else None,
                cycle_start=start,
                renews_on=renews_on(start, tenant.cycle_day) if tenant else None,
                pending=None if waiting is None else waiting.count(link.remote_id),
            )
        )
    return Overview(
        lines=lines,
        active=sum(1 for tenant in tenants if tenant.status == "active"),
        used_ms=None if use is None else sum(row.used_ms for row in use.values()),
        pool_ms=sum(tenant.pool_ms for tenant in tenants),
        pending=None if waiting is None else len(waiting),
        unlinked=len(unlinked),
    )


# --- the plan -------------------------------------------------------------------------------------------------------


def _plans(actor, key: str, client_id) -> tuple[AiPlan | None, list[AiPlan]]:
    rows = list(AiPlan.objects.for_user(actor, key).filter(client_id=client_id).order_by("-version"))
    return in_force(rows, timezone.localdate()), rows


def may_read_plan(actor) -> None:
    services._require(actor, VIEW)
    if not may_see_prices(actor):
        raise Forbidden("You do not have permission to do this.", "permission_denied")


def plan(actor, client_id) -> tuple[AiPlan | None, list[AiPlan]]:
    """The plan in force and every plan recorded, newest first."""
    may_read_plan(actor)
    services._require_enabled()
    services._panel_client(client_id)
    return _plans(actor, VIEW, client_id)


@audit.refusals("aireviewer.plan_recorded", target_type="client")
def set_plan(actor, client_id, *, values: dict, request=None) -> tuple[AiPlan | None, list[AiPlan]]:
    """Records a new plan and gives its minutes to the client on the service.

    The service is asked first and the row is written only after it said yes, so the panel never records a plan that is
    not in force; when the answer is lost nothing is recorded and the error says the outcome is unknown. Repeating is
    safe: the pool is set, not added to. A plan that starts before the one in force corrects an earlier month: it is
    recorded, and today's minutes stay as they are.

    ``cycle_day`` changes the renewal day in the same call. The service counts a month by its first day, so a new
    renewal day starts a new one at once: minutes used and extra minutes of the old one no longer count. What
    the old one used is kept in the panel's history first."""
    services._require(actor, MANAGE)
    services._require_enabled()
    services._panel_client(client_id, writable=True)
    link = services._link(actor, MANAGE, client_id)
    today = timezone.localdate()
    if values["starts_on"] > today:
        raise Invalid(
            "A plan that starts later cannot be recorded yet. Record it on its first day.", "plan_starts_later"
        )
    if values["kind"] == AiPlan.Kind.STANDARD:  # the standard of the plan's own first day, kept in its row
        standard = offer(actor, values["starts_on"])
        price_micro, minutes = standard.standard_price_micro, standard.standard_pool_ms // MS_PER_MINUTE
    else:
        price_micro, minutes = values["price_micro"], values["minutes"]
    if cycle_day := values.get("cycle_day"):
        services.keep_usage_before_a_new_cycle(link)
    action = "aireviewer.plan_recorded"
    details = {
        "remote_ref": link.remote_id,
        "kind": values["kind"],
        "pool_minutes": minutes,
        "starts_on": values["starts_on"].isoformat(),
        **({"cycle_day": cycle_day} if cycle_day else {}),
    }
    services._authorise(actor, request, TENANT_PURPOSE, action, link.client_id, details)

    def change() -> None:
        # The client's link stays locked during the one call, so of two changes the last to reach the service is also
        # the last recorded. Only this client's writers wait; the audit chain is locked after the call, never during.
        with transaction.atomic():
            # guard: unscoped-ok: locks the link the caller holds, so a client's plans are numbered one at a time
            AiTenant.objects.select_for_update().get(pk=link.pk)
            _, rows = _plans(actor, MANAGE, link.client_id)
            row = AiPlan(
                client_id=link.client_id,
                version=rows[0].version + 1 if rows else 1,
                kind=values["kind"],
                price_micro=price_micro,
                pool_ms=minutes * MS_PER_MINUTE,
                starts_on=values["starts_on"],
                created_by=actor,
            )
            applies = in_force([*rows, row], today) is row
            wanted = {"pool_minutes": minutes} if applies else {}
            if cycle_day:
                wanted["cycle_day"] = cycle_day
            if wanted:
                after = service.update_tenant(link.remote_id, wanted, changed_by=str(actor.pk))
                if (applies and after.pool_ms != row.pool_ms) or (cycle_day and after.cycle_day != cycle_day):
                    raise service.ServiceError(service.BAD_RESPONSE)
            row.save()
            services._record(
                "aireviewer.plan_recorded",
                actor,
                request,
                link.client_id,
                {**details, "minutes_set": applies, "phase": "done"},
            )

    try:
        services._write(actor, request, action, link.client_id, details, change)
    except DatabaseError:
        code = "plan_not_recorded"
        services._record(action, actor, request, link.client_id, {**details, "phase": "failed"}, refusal=code)
        raise ServiceFailed(
            "The plan was not recorded, but the client's minutes may already have changed. Record the plan again.", code
        ) from None
    return _plans(actor, MANAGE, link.client_id)


# --- packs ----------------------------------------------------------------------------------------------------------


def packs(actor, client_id) -> service.Packs:
    services._require(actor, VIEW)
    services._require_enabled()
    link = services._link(actor, VIEW, client_id)
    with services._reading():
        return service.get_packs(link.remote_id)


def _stale() -> Conflict:
    return Conflict("The packs were changed meanwhile. Reload and try again.", "stale_version")


@audit.refusals("aireviewer.packs_replaced", target_type="client")
def replace_packs(actor, client_id, *, version: int, wanted: list[dict], request=None) -> service.Packs:
    """Replaces the client's whole list, at the version the person read. A pack that stays keeps its id; a new one gets
    its id here. A request already sent keeps the pack and the price the client saw (the service stores them on it)."""
    services._require(actor, MANAGE)
    services._require_enabled()
    services._panel_client(client_id, writable=True)
    link = services._link(actor, MANAGE, client_id)
    with services._reading():
        held = service.get_packs(link.remote_id)
    if held.version != version:
        raise _stale()
    kept = [pack["id"] for pack in wanted if "id" in pack]
    if len(set(kept)) != len(kept) or not set(kept) <= {pack.id for pack in held.packs}:
        raise Invalid("A pack's id must be one from the list, once. Leave it out for a new pack.", "unknown_pack")
    body = {
        "version": version,
        "currency": "USD",
        "packs": [
            {
                "id": pack.get("id") or uuid.uuid4().hex,
                "minutes": pack["minutes"],
                "price_minor": pack["price_micro"] // MICRO_PER_CENT,
            }
            for pack in wanted
        ],
    }
    action = "aireviewer.packs_replaced"
    details = {"remote_ref": link.remote_id, "from_version": version, "pack_count": len(wanted)}
    services._authorise(actor, request, TENANT_PURPOSE, action, link.client_id, details)
    try:
        stored = services._write(
            actor, request, action, link.client_id, details, lambda: service.put_packs(link.remote_id, body)
        )
    except Conflict as exc:
        # guard: not-a-secret: compares an API error code to a fixed literal
        if exc.code != "remote_conflict":
            raise
        raise _stale() from None  # someone else's list was stored between the read and the call
    services._record("aireviewer.packs_replaced", actor, request, link.client_id, {**details, "phase": "done"})
    return stored


# --- requests for extra minutes -------------------------------------------------------------------------------------


def extra_requests(actor, status: str | None) -> list[tuple[service.ExtraRequest, AiTenant | None, Use | None]]:
    """The requests, each with its client's use of the current cycle (None: could not be read)."""
    rows = services.extra_requests(actor, status)
    if not rows:
        return []
    asking = {row.tenant_id for row, _ in rows}
    try:
        use = _current_use([tenant for tenant in service.list_tenants() if tenant.id in asking]) or {}
    except service.ServiceError:
        use = {}
    return [(row, link, use.get(row.tenant_id)) for row, link in rows]


def on_invoice(rows: list[service.ExtraRequest]) -> dict[uuid.UUID, str | None]:
    """What became of each request's price: ``"added"`` (on the client's next invoice, or already on one),
    ``"waiting_contract"`` (kept, but the client has no contract an invoice could be made for), ``"reversed"`` (a
    person in finance cancelled the charge), ``"no_price"``, ``"missing"`` (approved, but the charge is not there:
    approving again adds it), or None while it is not approved."""
    approved = [row for row in rows if row.status == "approved"]
    standing = finance.charges_standing(CHARGE_SOURCE, [row.id for row in approved if row.price_minor])
    states: dict[uuid.UUID, str | None] = dict.fromkeys(row.id for row in rows)
    for row in approved:
        states[row.id] = standing.get(str(row.id), "missing") if row.price_minor else "no_price"
    return states


def add_to_next_invoice(actor, link: AiTenant, row: service.ExtraRequest, *, already: bool, request=None) -> str:
    """Puts an approved request's price, as the client saw it, on the client's next invoice: a charge in finance that a
    person reviews on a draft and issues. Returns the state of :func:`on_invoice`, or ``"failed"``; it never undoes
    the approval, because the minutes are already given.

    The service and the panel's database cannot commit together, so this comes after the service said yes. One request
    is charged once however often it is approved (finance's own rule). A repeated approval (``already``) whose charge
    is missing adds it, with a step-up of its own: the repeat took none."""
    try:
        with transaction.atomic(), audit.batch():
            actor, permissions = rbac.lock_actor(actor)
            if MANAGE not in permissions:
                raise Forbidden("You do not have permission to do this.", "permission_denied")
            if already:
                rbac.require_session(actor, request)
                accounts.require_step_up(getattr(request, "staff_session", None), services.EXTRA_PURPOSE)
            finance.record_charge(
                actor,
                client=link.client,
                service="khatwa_ai",
                kind="extra_minutes",
                quantity=-(-row.ms // MS_PER_MINUTE),  # whole minutes, a part of one rounded up
                amount_minor=row.price_minor,
                currency=row.currency,  # finance refuses a charge without one; approving checks it first
                source=CHARGE_SOURCE,
                source_ref=str(row.id),
                request=request,
            )
    except Exception as exc:
        if already:  # nothing else was done: the person sees what is missing, a step-up included
            raise
        logger.error("ai minutes charge failed: %s", type(exc).__name__)  # the type only: no value reaches the log
        return "failed"
    return on_invoice([row])[row.id] or "failed"


def decide_extra(
    actor, request_id: uuid.UUID, decision: str, *, request=None
) -> tuple[service.ExtraRequest, AiTenant, bool, str | None]:
    """``services.decide_extra``, then the invoice. The last value is the answer's ``invoice_item``."""
    row, link, already = services.decide_extra(actor, request_id, decision, request=request)
    if decision != "approve":
        return row, link, already, None
    state = on_invoice([row])[row.id]
    if state == "missing":
        state = add_to_next_invoice(actor, link, row, already=already, request=request)
    return row, link, already, state
