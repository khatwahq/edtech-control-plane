"""What the panel does with the AI Speaking Reviewer (decision 52). The service holds the truth: the panel keeps only
which client a tenant belongs to (:class:`AiTenant`) and reads the rest when asked.

Every write goes: permission, the panel's own checks, then in one short transaction the session confirmed live, a
step-up consumed and a ``started`` audit event; then the call, outside any transaction (the audit chain's lock is never
held while waiting for another server); then a ``done`` event, or a refused one with the fixed code. So a write whose
answer is lost still shows in the log, as ``outcome_unknown``.

The one thing kept besides that link is a usage history (:class:`AiUsageMonth`): the service answers for the current
cycle only, so every usage the panel reads is recorded, when a report is opened and by :func:`snapshot_usage`.

A new client key is returned to the caller once and kept nowhere: not stored, logged, audited or put in an error."""

from __future__ import annotations

import uuid
from contextlib import contextmanager
from datetime import datetime, timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from accounts import services as accounts
from audit import services as audit
from core.periods import month_of
from fleet.models import Client
from rbac import services as rbac

from . import client as service
from .exceptions import Conflict, Forbidden, Invalid, NotFound, ServiceFailed
from .models import COSTS, KEYS, MANAGE, VIEW, AiTenant, AiUsageMonth

TENANT_PURPOSE = "aireviewer.tenant"
KEY_PURPOSE = "aireviewer.key"
EXTRA_PURPOSE = "aireviewer.extra"
MS_PER_MINUTE = 60_000


def enabled() -> bool:
    return service.configured()


def _require_enabled() -> None:
    if not enabled():
        raise Conflict("The AI Speaking Reviewer integration is off.", "ai_reviewer_off")


def _require(actor, key: str) -> None:
    if key not in rbac.effective_permissions(actor):
        raise Forbidden("You do not have permission to do this.", "permission_denied")


# Checked by the view before it reads the request or looks anything up: a refused caller gets 403 (audited).
@audit.refusals("aireviewer.tenant_updated", target_type="client")
def may_manage(actor, *, request=None) -> None:
    _require(actor, MANAGE)


@audit.refusals("aireviewer.key_issued", target_type="client")
def may_issue_keys(actor, *, request=None) -> None:
    _require(actor, KEYS)


# what the service said -> the panel's error: (class, code, message)
_ERRORS = {
    service.NOT_CONFIGURED: (Conflict, "ai_reviewer_off", "The AI Speaking Reviewer integration is off."),
    service.NOT_FOUND: (NotFound, "remote_not_found", "The AI Speaking Reviewer does not have this."),
    service.CONFLICT: (
        Conflict,
        "remote_conflict",
        "The AI Speaking Reviewer refused this: it conflicts with what it holds.",
    ),
    service.REJECTED: (Invalid, "remote_rejected", "The AI Speaking Reviewer refused these values."),
    **{
        kind: (ServiceFailed, f"ai_reviewer_{kind}", message)
        for kind, message in (
            (service.TOO_SOON, "The AI Speaking Reviewer was asked again too soon. Wait a minute."),
            (service.NETWORK, "The AI Speaking Reviewer could not be reached."),
            (service.UNAUTHORIZED, "The AI Speaking Reviewer refused the panel's credential."),
            (service.BAD_RESPONSE, "The AI Speaking Reviewer gave an answer the panel does not understand."),
        )
    },
}
UNKNOWN_MESSAGE = "The answer was lost, so the change may or may not have been made. Reload and check before repeating."


def _failed(exc: service.ServiceError, *, write: bool = False):
    """The API error of a failed call. A write that may have arrived has an unknown outcome."""
    if write and exc.code in (service.NETWORK, service.BAD_RESPONSE):
        return ServiceFailed(UNKNOWN_MESSAGE, "outcome_unknown")
    error, code, message = _ERRORS[exc.code]
    return error(message, code)


@contextmanager
def _reading():
    try:
        yield
    except service.ServiceError as exc:
        raise _failed(exc) from None


def _panel_client(pk, *, writable: bool = False) -> Client:
    # guard: unscoped-ok: the client the caller named; every aireviewer permission is scope all
    found = Client.objects.filter(pk=pk).first()
    if found is None:
        raise NotFound("This client does not exist.", "not_found")
    if writable and found.status == Client.Status.ARCHIVED:
        raise Conflict("This client is archived.", "client_archived")
    return found


def _link(actor, key: str, client_id) -> AiTenant:
    link = AiTenant.objects.for_user(actor, key).select_related("client").filter(client_id=client_id).first()
    if link is None:
        _panel_client(client_id)
        raise NotFound("This client is not set up on the AI Speaking Reviewer.", "tenant_not_linked")
    return link


def _authorise(actor, request, purpose: str, action: str, client_id, details: dict) -> None:
    with transaction.atomic():
        rbac.require_session(actor, request)
        accounts.require_step_up(getattr(request, "staff_session", None), purpose)
        _record(action, actor, request, client_id, {**details, "phase": "started"})


def _record(action: str, actor, request, client_id, details: dict, *, refusal: str = "") -> None:
    audit.record(
        action,
        actor=actor,
        target_type="client",
        target_id=client_id,
        outcome=audit.REFUSED if refusal else audit.SUCCESS,
        request=request,
        details={**details, "refusal": refusal} if refusal else details,
    )


def _write(actor, request, action: str, client_id, details: dict, call):
    """Runs one write call after ``_authorise``; a failure is recorded with its code."""
    try:
        return call()
    except service.ServiceError as exc:
        error = _failed(exc, write=True)
        _record(action, actor, request, client_id, {**details, "phase": "failed"}, refusal=error.code)
        raise error from None


# --- reads ----------------------------------------------------------------------------------------------------------


def overview(actor) -> tuple[list[tuple[AiTenant, service.Tenant | None]], list[service.Tenant]]:
    """The linked clients with their tenant as the service has it now, and the tenants linked to no client."""
    _require(actor, VIEW)
    _require_enabled()
    links = list(AiTenant.objects.for_user(actor, VIEW).select_related("client").order_by("client__name"))
    with _reading():
        tenants = {tenant.id: tenant for tenant in service.list_tenants()}
    linked = [(link, tenants.get(link.remote_id)) for link in links]
    taken = {link.remote_id for link in links}
    return linked, [tenant for tenant in tenants.values() if tenant.id not in taken]


def report(actor, client_id) -> tuple[AiTenant, service.Tenant, service.Standing, service.Usage, bool]:
    """A client's plan, standing and usage in its current cycle. The last value says whether the reader may see what
    the usage costs us."""
    _require(actor, VIEW)
    _require_enabled()
    link = _link(actor, VIEW, client_id)
    with _reading():
        tenant = service.get_tenant(link.remote_id)
        standing = service.standing(link.remote_id)
        read_at = timezone.now()
        usage = service.usage(link.remote_id)
    record_usage(link, usage, read_at)
    return link, tenant, standing, usage, COSTS in rbac.effective_permissions(actor)


def keys(actor, client_id) -> list[service.Key]:
    _require(actor, VIEW)
    _require_enabled()
    link = _link(actor, VIEW, client_id)
    with _reading():
        return service.list_keys(link.remote_id)


def extra_requests(actor, status: str | None) -> list[tuple[service.ExtraRequest, AiTenant | None]]:
    _require(actor, VIEW)
    _require_enabled()
    if status is not None and status not in service.REQUEST_STATUSES:
        raise Invalid("Unknown status.", "invalid_status")
    with _reading():
        rows = service.list_extra_requests(status)
    links = {link.remote_id: link for link in AiTenant.objects.for_user(actor, VIEW).select_related("client")}
    return [(row, links.get(row.tenant_id)) for row in rows]


# --- usage history --------------------------------------------------------------------------------------------------


def record_usage(link: AiTenant, usage: service.Usage, read_at: datetime) -> bool:
    """Keeps a reading. A new row only when it differs from the newest one of its cycle, so reading again changes
    nothing; a reading older than the newest (a slower answer) is dropped. Says whether a row was added."""
    values = {name: getattr(usage, name) for name in ("attempts", "billed_ms", "cost_micro_usd", "storage_bytes")}
    with transaction.atomic():
        # guard: unscoped-ok: locks the link the caller holds, so two readings of one client are compared in turn
        AiTenant.objects.select_for_update().get(pk=link.pk)
        # guard: unscoped-ok: the newest reading of this client and cycle, compared here and shown to nobody
        rows = AiUsageMonth.objects.filter(client_id=link.client_id, period_start=usage.cycle_start)
        newest = rows.order_by("-read_at").first()
        if newest and (newest.read_at > read_at or all(getattr(newest, name) == v for name, v in values.items())):
            return False
        AiUsageMonth.objects.create(client_id=link.client_id, period_start=usage.cycle_start, read_at=read_at, **values)
    return True


def keep_usage_before_a_new_cycle(link: AiTenant) -> None:
    """A new renewal day starts a new cycle on the service at once, and it answers for the current cycle only: what was
    used since the last reading would never reach the history. So the cycle that ends is read and kept first; when it
    cannot be read the change is refused, before anything is sent."""
    read_at = timezone.now()
    with _reading():
        usage = service.usage(link.remote_id)
    record_usage(link, usage, read_at)


def snapshot_usage() -> tuple[int, int, list[str]]:
    """Reads the current usage of every linked client, for the system (no user, read calls only). Returns how many
    rows were added, how many readings added none, and the error code of each failed call: one client's failure does
    not stop the others."""
    added = unchanged = 0
    failed: list[str] = []
    # guard: unscoped-ok: the system's snapshot covers every linked client, archived ones too
    for link in AiTenant.objects.all():
        read_at = timezone.now()
        try:
            usage = service.usage(link.remote_id)
        except service.ServiceError as exc:
            failed.append(exc.code)
            continue
        if record_usage(link, usage, read_at):
            added += 1
        else:
            unchanged += 1
    return added, unchanged, failed


# --- the tenant -----------------------------------------------------------------------------------------------------


@audit.refusals("aireviewer.tenant_linked", target_type="client")
def link_client(actor, client_id, *, values: dict, request=None) -> tuple[AiTenant, service.Tenant, bool]:
    """Sets a client up: the tenant with the client's slug is adopted if the service already has one (an earlier try
    whose answer was lost, or one made by hand), else created. ``adopted`` says which: an adopted tenant keeps its own
    minutes, whatever ``values`` says."""
    _require(actor, MANAGE)
    _require_enabled()
    client = _panel_client(client_id, writable=True)
    if AiTenant.objects.for_user(actor, MANAGE).filter(client=client).exists():
        raise Conflict("This client is already set up.", "already_linked")
    if len(client.slug) < 2:
        raise Invalid("The AI Speaking Reviewer needs a slug of at least two characters.", "slug_too_short")
    with _reading():
        found = next((tenant for tenant in service.list_tenants() if tenant.slug == client.slug), None)
    action = "aireviewer.tenant_linked"
    details = {**values, "adopted": found is not None}
    _authorise(actor, request, TENANT_PURPOSE, action, client.pk, details)
    if found is None:
        body = {"slug": client.slug, "name": client.name, **values}
        found = _write(actor, request, action, client.pk, details, lambda: service.create_tenant(body))
    try:
        with transaction.atomic():
            link = AiTenant.objects.create(client=client, remote_id=found.id, linked_by=actor)
            _record(
                "aireviewer.tenant_linked",
                actor,
                request,
                client.pk,
                {**details, "remote_ref": found.id, "phase": "done"},
            )
    except IntegrityError:
        raise Conflict("This client or tenant was linked meanwhile.", "already_linked") from None
    return link, found, details["adopted"]


@audit.refusals("aireviewer.tenant_updated", target_type="client")
def update_tenant(actor, client_id, *, values: dict, request=None) -> tuple[AiTenant, service.Tenant]:
    """Changes the monthly pool, the default student allowance, the cycle day, active/suspended, or prosody.

    Prosody (intonation and rhythm, scored too) costs us more for each hour of audio. The service charges it in its own
    ledger, so the cost report already holds it and nothing here adds it. A service that does not know the setting
    would ignore it: that is refused before anything is sent, never shown as saved."""
    _require(actor, MANAGE)
    _require_enabled()
    if not values:
        raise Invalid("Nothing to change.", "nothing_to_change")
    link = _link(actor, MANAGE, client_id)
    with _reading():
        before = service.get_tenant(link.remote_id)
    if "prosody_enabled" in values and before.prosody_enabled is None:
        raise Conflict("The AI server does not have this option yet. Update it first.", "prosody_not_supported")
    if values.get("cycle_day", before.cycle_day) != before.cycle_day:
        keep_usage_before_a_new_cycle(link)
    action = "aireviewer.tenant_updated"
    details = {
        **values,
        "remote_ref": link.remote_id,
        "previous_pool_ms": before.pool_ms,
        "previous_student_ms": before.default_student_ms,
        "previous_cycle_day": before.cycle_day,
        "previous_status": before.status,
        "previous_prosody": before.prosody_enabled,
    }
    _authorise(actor, request, TENANT_PURPOSE, action, link.client_id, details)

    def change() -> service.Tenant:
        after = service.update_tenant(link.remote_id, values, changed_by=str(actor.pk))
        if "prosody_enabled" in values and after.prosody_enabled is not values["prosody_enabled"]:
            raise service.ServiceError(service.BAD_RESPONSE)  # it said yes and holds something else: not done
        return after

    after = _write(actor, request, action, link.client_id, details, change)
    _record("aireviewer.tenant_updated", actor, request, link.client_id, {**details, "phase": "done"})
    return link, after


# --- keys -----------------------------------------------------------------------------------------------------------


@sensitive_variables()
@audit.refusals("aireviewer.key_issued", target_type="client")
def issue_key(actor, client_id, *, label: str, request=None) -> service.IssuedKey:
    """A new key for a client's platform, returned once. If the answer is lost the key exists on the service and
    nobody has its value: it shows in the list, and is revoked there."""
    _require(actor, KEYS)
    _require_enabled()
    link = _link(actor, KEYS, client_id)
    _panel_client(link.client_id, writable=True)
    action = "aireviewer.key_issued"
    details = {"remote_ref": link.remote_id}
    _authorise(actor, request, KEY_PURPOSE, action, link.client_id, details)
    issued = _write(actor, request, action, link.client_id, details, lambda: service.create_key(link.remote_id, label))
    _record(
        "aireviewer.key_issued",
        actor,
        request,
        link.client_id,
        {**details, "credential_ref": issued.key.id, "phase": "done"},
    )
    return issued


@audit.refusals("aireviewer.key_revoked", target_type="client")
def revoke_key(actor, client_id, key_id: uuid.UUID, *, request=None) -> service.Key:
    """Revokes a key; repeating it is harmless (the service keeps the first revocation)."""
    _require(actor, KEYS)
    _require_enabled()
    link = _link(actor, KEYS, client_id)
    action = "aireviewer.key_revoked"
    details = {"remote_ref": link.remote_id, "credential_ref": key_id}
    _authorise(actor, request, KEY_PURPOSE, action, link.client_id, details)
    revoked = _write(
        actor, request, action, link.client_id, details, lambda: service.revoke_key(link.remote_id, key_id)
    )
    _record("aireviewer.key_revoked", actor, request, link.client_id, {**details, "phase": "done"})
    return revoked


# --- extra minutes --------------------------------------------------------------------------------------------------


def _find_request(request_id: uuid.UUID) -> service.ExtraRequest:
    with _reading():
        for status in ("pending", None):  # the pending list is short; the full one only for a decided request
            for row in service.list_extra_requests(status):
                if row.id == request_id:
                    return row
    raise NotFound("This request does not exist.", "not_found")


@audit.refusals("aireviewer.extra_decided", target_type="client")
def decide_extra(
    actor, request_id: uuid.UUID, decision: str, *, request=None
) -> tuple[service.ExtraRequest, AiTenant, bool]:
    """Approves (the minutes are added to the client's current cycle) or rejects a request. Safe to repeat: a request
    already decided the same way is returned as it is (``already``), with no step-up and no second change; decided the
    other way it is a 409. The service locks the request, so two approvals can never add the minutes twice."""
    _require(actor, MANAGE)
    _require_enabled()
    wanted = {"approve": "approved", "reject": "rejected"}[decision]
    row = _find_request(request_id)
    link = AiTenant.objects.for_user(actor, MANAGE).select_related("client").filter(remote_id=row.tenant_id).first()
    if link is None:
        raise Conflict("This request's tenant is linked to no client of the panel.", "tenant_not_linked")
    if row.status == wanted:
        return row, link, True
    if row.status != "pending":
        raise Conflict(f"This request was already {row.status}.", "already_decided")
    if decision == "approve":
        _panel_client(link.client_id, writable=True)
        if row.price_minor and row.currency is None:  # before the minutes are given: nobody guesses a currency
            raise Conflict("This request has a price without a currency. It cannot be approved.", "price_unclear")
    body = {"decided_by": str(actor.pk)}
    if decision == "approve":
        with _reading():  # the minutes go into the cycle the panel saw, or nowhere: the service refuses if it moved
            body["expected_cycle_start"] = service.standing(link.remote_id).cycle_start.isoformat()
    action = "aireviewer.extra_decided"
    details = {"remote_ref": link.remote_id, "request_ref": row.id, "decision": decision, "duration_ms": row.ms}
    _authorise(actor, request, EXTRA_PURPOSE, action, link.client_id, details)
    try:
        decided = _write(
            actor,
            request,
            action,
            link.client_id,
            details,
            lambda: service.decide_extra_request(row.id, decision, body),
        )
    except Conflict as exc:
        # guard: not-a-secret: compares an API error code to a fixed literal
        if exc.code != "remote_conflict":
            raise
        row = _find_request(request_id)  # someone else decided it, or the cycle moved, between the read and the call
        if row.status == "pending":
            raise Conflict("The client's month changed meanwhile. Reload and decide again.", "cycle_moved") from None
        if row.status != wanted:
            raise Conflict(f"This request was already {row.status}.", "already_decided") from None
        return row, link, True
    _record("aireviewer.extra_decided", actor, request, link.client_id, {**details, "phase": "done"})
    return decided, link, False


# --- for the Reports section (docs/design/reports.md §4) -------------------------------------------------------------
# The money and the clients tab import this module, so they are imported when called. A service that is off or does not
# answer is a reason beside ``None``, not an error: the report has other figures to show.


def may_read_money(actor) -> None:
    from . import money

    money.may_read(actor)


def linked_clients(actor) -> set:
    """The ids of the clients linked to the service."""
    return set(AiTenant.objects.for_user(actor, VIEW).values_list("client_id", flat=True))


def money_report(actor, period) -> tuple[dict | None, str | None]:
    """``(money.report, None)``, or ``(None, why)``."""
    from . import money

    try:
        return money.report(actor, period), None
    except (Conflict, ServiceFailed) as exc:
        return None, exc.code


def minutes_now(actor) -> tuple[list[dict] | None, str | None]:
    """Each linked client's minutes in the cycle it is in today, or ``(None, why)``. ``runs_out_on``: the day they are
    used up at the pace of the cycle so far, when that is before the cycle renews."""
    from . import clients_tab

    try:
        lines = clients_tab.overview(actor).lines
    except (Conflict, ServiceFailed) as exc:
        return None, exc.code
    today, found = clients_tab.service_today(), []
    for line in lines:
        if line.tenant is None or line.use is None:
            continue
        left = max(line.use.limit_ms - line.use.used_ms, 0)
        passed = (today - line.cycle_start).days + 1
        ends = today + timedelta(days=left * passed // line.use.used_ms) if line.use.used_ms else None
        found.append(
            {
                "client": line.link.client_id,
                "used_ms": line.use.used_ms,
                "limit_ms": line.use.limit_ms,
                "left_ms": left,
                "renews_on": line.renews_on.isoformat(),
                "runs_out_on": ends.isoformat() if ends and ends < line.renews_on else None,
            }
        )
    return found, None


def provider_cost_by_month(actor, client_id=None) -> dict:
    """``{month: (what the providers charged in millionths of a dollar, milliseconds used)}`` by the month a cycle
    started in, from the panel's own history of the usage."""
    rows = AiUsageMonth.objects.for_user(actor, VIEW)
    if client_id is not None:
        rows = rows.filter(client_id=client_id)
    found: dict = {}
    for start, cost, used in rows.latest_per_cycle().values_list("period_start", "cost_micro_usd", "billed_ms"):
        before = found.get(month_of(start), (0, 0))
        found[month_of(start)] = (before[0] + cost, before[1] + used)
    return found
