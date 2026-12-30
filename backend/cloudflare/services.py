"""The setup of a client's domain, or of a server's own one, on Cloudflare (decision 50): the web side records what a
person asked for and queues it; the default worker (the only process with the token) runs it (:func:`run`). Every step
reads Cloudflare's state first and writes only the difference, so it can be run again after any failure.

A server with a domain of its own (``fleet.Server.domain``) has a setup of its own, under the same client. A domain has
one owner (fleet's rule), so a setup's domain says whose it is: ``own_server``. The records of the client's domain are
never pointed at a server with its own domain, nor the reverse (``gate.server_of``).
"""

from __future__ import annotations

import logging
from datetime import timedelta

from celery.exceptions import SoftTimeLimitExceeded
from django.conf import settings
from django.db import transaction
from django.db.models import Exists, F, OuterRef, Q
from django.db.models.functions import Greatest
from django.utils import timezone

from accounts import services as accounts
from audit import services as audit
from core.querysets import ALL
from fleet.models import Client, Server
from rbac import services as rbac

from . import dns, gate, news
from .api import ApiError, Cloudflare
from .exceptions import Conflict, Invalid, NotFound
from .models import DomainRecord, DomainSetup

logger = logging.getLogger(__name__)

PURPOSE = "clients.domain_manage"
KEY = "clients.domain.manage"
RUN_TASK = "cloudflare.tasks.run"
STUCK = timedelta(minutes=10)
# The task's limits (tasks.run), both below STUCK: a step is over before it may be declared stuck and asked for again.
SOFT_LIMIT = timedelta(minutes=8)
HARD_LIMIT = timedelta(minutes=9)
ACTIVE = "active"
REFRESH_AFTER = timedelta(hours=23)  # under the wizard's day, so a healthy zone never reads as stale
REFRESH_RETRY = timedelta(hours=1)
POLLED = 20  # zones waiting for their nameservers that one tick asks about, the longest unasked first
TICK = timedelta(minutes=5)  # how often ``tick`` runs (CELERY_BEAT_SCHEDULE; a test holds them together)
A, S = DomainSetup.Action, DomainSetup.ActionState

UPLOAD_WARNING = (
    "Cloudflare limits one request body to 100 MB on the Free and Pro plans, and lecture videos are uploaded to the "
    "API host in one request: proxy the API host only if every upload is smaller, or large uploads will fail."
)


class Stop(Exception):
    """A step that cannot go on, with a fixed code."""

    def __init__(self, code: str, numbers=()):
        super().__init__(code)
        self.code, self.numbers = code, list(numbers)


def enabled() -> bool:
    return bool(settings.CLOUDFLARE_ACCOUNT_ID and gate.panel_networks())


def is_panel_address(address) -> bool:
    """Whether ``address`` (an ``ipaddress`` object) is one of the panel host's own (CLOUDFLARE_PANEL_ADDRESSES)."""
    return any(address in network for network in gate.panel_networks())


def recorded_domain(client: Client, server: Server | None = None) -> str:
    """The client's domain, or ``server``'s own one, as it is recorded ("": none)."""
    return ((client if server is None else server).domain or "").strip().lower().rstrip(".")


def domain_of(client: Client, server: Server | None = None) -> str:
    domain = recorded_domain(client, server)
    if not domain and server is not None:
        raise Conflict("This server has no domain of its own: it uses its client's.", "no_own_domain")
    if not domain:
        raise Invalid("Record the client's domain first.", "no_domain")
    if any(host == domain or host.endswith("." + domain) for host in gate.panel_hosts()):
        raise Invalid("The panel itself is served under this domain.", "panel_domain")
    return domain


def client_of(pk) -> Client:
    # guard: unscoped-ok: the view has checked the permission (scope all)
    client = Client.objects.filter(pk=pk).exclude(status=Client.Status.ARCHIVED).first()
    if client is None:
        raise NotFound("This client does not exist.", "not_found")
    return client


def server_with_client(pk) -> Server:
    """The server whose own domain a request is about, with its client."""
    # guard: unscoped-ok: the view has checked the permission (scope all)
    server = Server.objects.select_related("client").filter(pk=pk, archived_at__isnull=True).first()
    if server is None or server.client is None or server.client.status == Client.Status.ARCHIVED:
        raise NotFound("This server does not exist, or has no client.", "not_found")
    return server


def setup_of(client: Client, server: Server | None = None) -> DomainSetup | None:
    # guard: unscoped-ok: the view has checked the permission (scope all)
    return DomainSetup.objects.filter(client=client, domain=recorded_domain(client, server)).first()


def own_server(row: DomainSetup) -> Server | None:
    """The server of this client whose own domain ``row`` sets up; None: it is the client's domain (or nobody's now)."""
    # guard: unscoped-ok: a system read of the server a setup belongs to
    return Server.objects.filter(client_id=row.client_id, domain=row.domain).first()


def domain_hold(server: Server) -> tuple[str, str] | None:
    """Why the server's own domain may not change now (``fleet.register_domain_hold``): a step of its own domain, or
    one that points records at it, is under way."""
    mine = Q(params__server=str(server.pk))
    if server.domain:
        mine |= Q(client_id=server.client_id, domain=server.domain)
    # guard: unscoped-ok: whether a step for this server is under way
    rows = DomainSetup.objects.filter(mine, action_state__in=(S.QUEUED, S.RUNNING))
    if rows.filter(action_at__gt=timezone.now() - STUCK).exists():
        return "A domain step of this server is still running: wait for it to finish.", "busy"
    return None


def next_check_at(row: DomainSetup | None):
    """When the worker is due to ask Cloudflare about this zone again by itself (``tick``), never a past time: now, when
    it is due already. A waiting zone counts those ahead of it, ``POLLED`` a tick. None: it will not (no zone,
    Cloudflare off, a step in progress, or no longer the client's domain). A stuck step is ended by the next tick, so it
    does not count as one in progress. The tick that finds it due runs within ``TICK``."""
    if row is None or not row.zone_id or not enabled():
        return None
    now = timezone.now()
    if row.zone_status != ACTIVE:
        asked = max(filter(None, (row.zone_tried_at, row.zone_checked_at)), default=None)
        due = asked + TICK if asked else now
        earlier = Q(asked_at__isnull=True)
        if asked:
            earlier |= Q(asked_at__lt=asked)
        ahead = _waiting().filter(earlier).exclude(pk=row.pk)
        return max(due, now) + TICK * (ahead.count() // POLLED)
    stuck = row.action_state == S.RUNNING and row.action_at is not None and row.action_at < now - STUCK
    if (row.action_state in (S.QUEUED, S.RUNNING) and not stuck) or (
        row.domain != row.client.domain and own_server(row) is None
    ):
        return None
    due = row.records_checked_at + REFRESH_AFTER if row.records_checked_at else now
    if row.records_tried_at:
        due = max(due, row.records_tried_at + REFRESH_RETRY)
    return max(due, now)


def _waiting():
    """The zones that wait for their nameservers, each with ``asked_at``: its last try or answer, whichever is later."""
    # guard: unscoped-ok: the worker's own sweep, and a count of it
    rows = DomainSetup.objects.exclude(zone_id="").exclude(zone_status=ACTIVE)
    return rows.annotate(asked_at=Greatest("zone_tried_at", "zone_checked_at"))  # null only when both are


def _details(row: DomainSetup, **more) -> dict:
    return {"client_id": str(row.client_id), "domain": row.domain, **more}


def _record(action: str, row: DomainSetup, actor, request=None, **details) -> None:
    audit.record(
        action, actor=actor, target_type="client_domain", target_id=row.pk, request=request,
        details=_details(row, **details),
    )  # fmt: skip


def _lock_server(pk) -> Server | None:
    """Step 2b (DEVELOPMENT.md, "Lock order"): a change of the server's own domain waits for this one, or is seen."""
    # guard: unscoped-ok: the caller has checked the permission; the one server the step names
    return Server.objects.select_for_update(no_key=True).filter(pk=pk).first()


def request_action(
    user, session, client: Client, action: str, params: dict, *, own: Server | None = None, request=None
) -> DomainSetup:
    """Checks, takes the step-up (every write), records the request and queues it. ``check`` only reads. The actor and
    the session are confirmed again under their locks (rbac.services, lock order). ``own``: the server whose own domain
    the step is about; None: the client's domain."""
    if not enabled():
        raise Conflict("Cloudflare is not set up on this panel.", "cloudflare_disabled")
    domain = domain_of(client, own)
    with transaction.atomic():
        user, permissions = rbac.lock_actor(user)
        if permissions.get(KEY) != ALL:
            raise rbac.Forbidden("You do not have permission to do this.", "permission_denied")
        if own is not None:
            now = _lock_server(own.pk)
            if now is None or now.client_id != client.pk or now.domain != domain:
                raise Conflict("The server's domain changed meanwhile: reload.", "domain_changed")
        elif params.get("server"):
            _lock_server(params["server"])
        # guard: unscoped-ok: the view has checked the permission (scope all)
        row, _ = DomainSetup.objects.get_or_create(client=client, domain=domain)
        # guard: unscoped-ok: the same row, locked
        row = DomainSetup.objects.select_for_update().get(pk=row.pk)
        if row.action_state in (S.QUEUED, S.RUNNING) and timezone.now() - row.action_at < STUCK:
            raise Conflict("A step is still running: wait for it to finish.", "busy")
        if action != A.ZONE and not row.zone_id:
            raise Conflict("Add the domain to Cloudflare first.", "no_zone")
        server = None
        if action in (A.RECORDS, A.PROXY):
            server = gate.server_of(client, params.get("server"), domain)
            if server is None or gate.address_of(server) is None:
                raise Invalid(gate.MESSAGES["server_unknown"], "server_unknown")
        if action == A.PROXY:
            if row.zone_status != ACTIVE:
                raise Conflict("The zone is not active yet: change the nameservers first.", "zone_not_active")
            found = gate.blockers(row, server)
            if found:
                raise Conflict(gate.MESSAGES[found[0]], found[0])
        rbac.require_session(user, request)
        if action != A.CHECK:
            accounts.require_step_up(session, PURPOSE)
        row.action, row.action_state, row.action_at = action, S.QUEUED, timezone.now()
        row.params, row.requested_by, row.error, row.error_numbers = params, user, "", []
        row.save()
        if action != A.CHECK:
            _record("domain.requested", row, user, request, step=str(action))
        pk = str(row.pk)
        transaction.on_commit(lambda: _send(pk))
    return row


def _send(pk: str) -> None:
    from celery import current_app

    current_app.send_task(RUN_TASK, args=[pk])


def confirm_real_ip(
    user, session, client: Client, server_id, label: str, *, own: Server | None = None, request=None
) -> DomainSetup:
    """An Owner states that the server's host nginx has the platform's Cloudflare real-IP file, loaded."""
    domain = domain_of(client, own)
    server = gate.server_of(client, server_id, domain)
    if server is None or gate.address_of(server) is None:
        raise Invalid(gate.MESSAGES["server_unknown"], "server_unknown")
    if label != server.label:
        raise Invalid("Type the server's label to confirm.", "label_mismatch")
    with transaction.atomic():
        user, _ = rbac.lock_actor(user)
        if not rbac.is_owner(user):
            raise rbac.Forbidden("Only an Owner can do this.", "owner_only")
        # guard: unscoped-ok: the view has checked the Owner role
        row, _ = DomainSetup.objects.get_or_create(client=client, domain=domain)
        rbac.require_session(user, request)
        accounts.require_step_up(session, PURPOSE)
        row.real_ip_server, row.real_ip_address = server, server.address
        row.real_ip_by, row.real_ip_at = user, timezone.now()
        row.save()
        _record("domain.real_ip_confirmed", row, user, request, server_id=str(server.pk))
    return row


# --- the worker's side ---------------------------------------------------------------------------------------------


def run(pk, api_factory=Cloudflare) -> None:
    """Claims one queued step and runs it. A second delivery of the same message finds nothing to claim."""
    now = timezone.now()
    # guard: unscoped-ok: the worker claims the one row its message names
    if not DomainSetup.objects.filter(pk=pk, action_state=S.QUEUED).update(action_state=S.RUNNING, action_at=now):
        return
    # guard: unscoped-ok: the row just claimed
    row = DomainSetup.objects.select_related("client", "requested_by").get(pk=pk)
    steps = {A.ZONE: _zone, A.CHECK: _check_step, A.RECORDS: _records, A.PROXY: _proxy, A.UNPROXY: _unproxy}
    try:
        if domain_of(row.client, own_server(row)) != row.domain:
            raise Stop("domain_changed")
        steps[row.action](row, api_factory())
    except (Stop, ApiError) as exc:
        _finish(row, S.FAILED, exc.code, exc.numbers)
    except (Invalid, Conflict) as exc:
        _finish(row, S.FAILED, exc.code)
    except SoftTimeLimitExceeded:
        _finish(row, S.FAILED, "timeout")
    except Exception:
        logger.exception("domain step %s failed", row.action)
        _finish(row, S.FAILED, "worker_error")
    else:
        _finish(row, S.DONE, row.error)


def _finish(row: DomainSetup, state: str, error: str, numbers=()) -> None:
    row.action_state, row.action_at, row.error, row.error_numbers = state, timezone.now(), error, list(numbers)
    row.save()
    if state == S.FAILED:
        _record("domain.failed", row, row.requested_by or "system", step=row.action, error=error)


def _take_zone(row: DomainSetup, zone: dict) -> None:
    row.zone_id, row.zone_status, row.name_servers = zone["id"], zone["status"], zone["name_servers"]
    row.zone_checked_at = timezone.now()


def _zone(row: DomainSetup, api) -> None:
    account = settings.CLOUDFLARE_ACCOUNT_ID
    zone = api.find_zone(row.domain, account)
    if zone is None:
        zone = api.create_zone(row.domain, account)
        row.zone_created_by_panel = True
        _take_zone(row, zone)
        _record("domain.zone_added", row, row.requested_by, created=True)
    else:
        # found, not created: unless this row already says it was ours, it is treated as somebody else's
        if row.zone_id != zone["id"]:
            row.zone_created_by_panel = False
            _record("domain.zone_added", row, row.requested_by, created=False)
        _take_zone(row, zone)


def _check(row: DomainSetup, api) -> None:
    _take_zone(row, api.get_zone(row.zone_id))


def _observe(row: DomainSetup, api) -> None:
    """Reads the address records of the four names (GET only) into the stored snapshot."""
    row.observed = {
        name: [
            {"type": r["type"], "content": r["content"], "proxied": r["proxied"]}
            for r in api.records(row.zone_id, dns.fqdn(name, row.domain))
            if r["type"] in dns.ADDRESS_TYPES
        ]
        for name in dns.NAMES
    }
    row.records_checked_at = timezone.now()


def _observe_after_write(row: DomainSetup, api) -> None:
    """A step that wrote records is done whether or not they can be read back: unread, the snapshot is not current."""
    try:
        _observe(row, api)
    except ApiError as exc:
        logger.warning("record read failed: %s", exc.code)


def _check_step(row: DomainSetup, api) -> None:
    _check(row, api)
    _observe(row, api)


def _server(row: DomainSetup):
    server = gate.server_of(row.client, row.params.get("server"), row.domain)
    if server is None or gate.address_of(server) is None:
        raise Stop("server_unknown")
    return server


def _gate(row: DomainSetup, server) -> None:
    found = gate.blockers(row, server)
    if found:
        raise Stop(found[0])


def _plan(row: DomainSetup, api, address: str, proxy) -> list[dict]:
    # guard: unscoped-ok: the panel's own rows of this setup
    rows = DomainRecord.objects.filter(setup=row)
    written = {r.record_id: (r.created_by_panel, r.type, r.content) for r in rows}
    items = []
    for name in dns.NAMES:
        existing = api.records(row.zone_id, dns.fqdn(name, row.domain))
        items.append(dns.plan_one(name, row.domain, address, existing, written, dns.marker(row.pk), proxy.get(name)))
    return items


def _write(row: DomainSetup, api, item: dict) -> None:
    """One allowed item: create, or PATCH the one record there is. The panel's row is saved after the write."""
    body = {"type": item["type"], "name": item["name"], "content": item["content"], "proxied": item["proxied"]}
    created = item["action"] == dns.CREATE
    if created:
        record_id = api.create_record(row.zone_id, {**body, "ttl": 1, "comment": dns.marker(row.pk)})
    else:
        record_id = item["record"]
        api.update_record(row.zone_id, record_id, body)
    was_proxied = not created and item["current"][0]["proxied"]
    # guard: unscoped-ok: the panel's own row of this record
    record, _ = DomainRecord.objects.get_or_create(
        setup=row, record_id=record_id, defaults={"name": item["name"], "created_by_panel": created or item["owned"]}
    )
    record.type, record.content, record.proxied = item["type"], item["content"], item["proxied"]
    record.proxied_by_panel = item["proxied"] and (record.proxied_by_panel or not was_proxied)
    record.save()
    _record(
        "domain.record_written", row, row.requested_by, record=item["name"], record_type=item["type"],
        proxied=item["proxied"], change=item["action"],
    )  # fmt: skip


def _apply(row: DomainSetup, api, items: list[dict], confirmed: set[str]) -> None:
    for item in items:
        if item["action"] != dns.KEEP and dns.allowed(item, confirmed):
            _write(row, api, item)


def _records(row: DomainSetup, api) -> None:
    """DNS only for new records; an existing record keeps its proxied state. Writes what is safe or confirmed and
    reports the rest."""
    server = _server(row)
    confirmed = set(row.params.get("confirm") or [])
    items = _plan(row, api, server.address, {})
    if any(i["proxied"] and i["action"] != dns.KEEP and dns.allowed(i, confirmed) for i in items):
        _gate(row, server)  # pointing a proxied record at a server is proxying it
    row.plan = items
    row.records_checked_at = None  # not current from the first write until read back
    _apply(row, api, items, confirmed)
    _observe_after_write(row, api)
    if not all(dns.allowed(item, confirmed) for item in items):
        row.error = "needs_confirmation"


def _cache_rule(row: DomainSetup, api) -> None:
    """Our one rule, last in the list (the last matching cache rule wins). Other people's rules are not touched."""
    rule = dns.cache_rule(row.pk, row.domain)
    ruleset = api.cache_ruleset(row.zone_id)
    if ruleset is None:
        api.create_cache_ruleset(row.zone_id, rule)
    else:
        rules = ruleset["rules"]
        ours = [r for r in rules if str(r.get("description", "")) == rule["description"]]
        if not ours:
            api.add_rule(row.zone_id, ruleset["id"], rule)
        else:
            current = ours[0]
            if any(current.get(key) != value for key, value in rule.items()):
                api.update_rule(row.zone_id, ruleset["id"], current.get("id"), rule)
            if rules[-1] is not current:
                api.update_rule(row.zone_id, ruleset["id"], current.get("id"), {"position": {"after": ""}})
    row.has_cache_rule = True


def _proxy(row: DomainSetup, api) -> None:
    """All or nothing before any write: the gate, an active zone, every record allowed. Then SSL Full (strict), the
    cache rule, and only then the proxying."""
    server = _server(row)
    _gate(row, server)
    _check(row, api)
    if row.zone_status != ACTIVE:
        raise Stop("zone_not_active")
    wanted = dict.fromkeys(dns.WEB, True)
    if row.params.get("proxy_api"):
        wanted["api"] = True
    confirmed = set(row.params.get("confirm") or [])
    row.plan = items = _plan(row, api, server.address, wanted)
    if not all(dns.allowed(item, confirmed) for item in items):
        raise Stop("needs_confirmation")
    # an "api" record left proxied from before is proxying too, and the gate above covers it
    if api.ssl_mode(row.zone_id) != "strict":
        if not row.zone_created_by_panel and not row.params.get("confirm_zone_settings"):
            raise Stop("needs_zone_confirmation")  # the SSL mode applies to every host of the zone
        api.set_ssl_strict(row.zone_id)
        _record("domain.ssl_strict", row, row.requested_by)
    row.ssl_strict = True
    _cache_rule(row, api)
    _gate(row, server)
    row.records_checked_at = None
    _apply(row, api, items, confirmed)
    _observe_after_write(row, api)


def _unproxy(row: DomainSetup, api) -> None:
    """The way back: DNS only again, for the records the panel itself proxied."""
    row.records_checked_at = None
    # guard: unscoped-ok: the panel's own rows of this setup
    for record in DomainRecord.objects.filter(setup=row, proxied_by_panel=True):
        if any(r["id"] == record.record_id for r in api.records(row.zone_id, record.name)):
            api.update_record(row.zone_id, record.record_id, {"proxied": False})
            _record(
                "domain.record_written", row, row.requested_by, record=record.name, record_type=record.type,
                proxied=False, change="update",
            )  # fmt: skip
        record.proxied = record.proxied_by_panel = False
        record.save()
    _observe_after_write(row, api)


def tick(api_factory=Cloudflare) -> None:
    """Every few minutes: re-send a lost message, end a stuck step, poll the zones that wait for their nameservers,
    and re-read once a day the active ones with their records."""
    if not enabled():
        return
    now = timezone.now()
    news.tell_connected(now)
    # guard: unscoped-ok: the worker's own sweep
    for row in DomainSetup.objects.filter(action_state=S.QUEUED, action_at__lt=now - timedelta(minutes=2))[:20]:
        _send(str(row.pk))
    # guard: unscoped-ok: the worker's own sweep
    DomainSetup.objects.filter(action_state=S.RUNNING, action_at__lt=now - STUCK).update(
        action_state=S.FAILED, error="timeout"
    )
    if _poll_waiting(api_factory, now):
        _refresh_active(api_factory, now)


def _poll_waiting(api_factory, now) -> bool:
    """Asks about the waiting zones whose turn it is. A zone that Cloudflare refuses (one deleted there) goes to the
    back of the line and never holds back the others. No connection ends the polling, not the tick; a rate limit ends
    both (False)."""
    for row in _waiting().order_by(F("asked_at").asc(nulls_first=True), "pk")[:POLLED]:
        row.zone_tried_at = now
        row.save(update_fields=["zone_tried_at", "updated_at"])
        try:
            zone = api_factory().get_zone(row.zone_id)
        except ApiError as exc:
            logger.warning("zone poll failed: %s", exc.code)
            reason = exc.code
            if reason == "rate_limited":
                return False
            if reason == "network":
                return True
            continue
        row.zone_status, row.name_servers, row.zone_checked_at = zone["status"], zone["name_servers"], now
        row.save(update_fields=["zone_status", "name_servers", "zone_checked_at", "updated_at"])
    return True


def _refresh_active(api_factory, now) -> None:
    """Zone and records of the active zones of current clients and of their servers' own domains, once a day, GET only.
    A failed one is tried again in an hour and does not hold back the others; a rate limit ends the sweep."""
    busy = (S.QUEUED, S.RUNNING)
    # guard: unscoped-ok: the worker's own sweep: the setups of servers' own domains
    owners = Server.objects.filter(client_id=OuterRef("client_id"), domain=OuterRef("domain"))
    due = (
        # guard: unscoped-ok: the worker's own sweep
        DomainSetup.objects.exclude(zone_id="")
        .filter(zone_status=ACTIVE)
        .filter(Q(domain=F("client__domain")) | Exists(owners))
        .exclude(client__status=Client.Status.ARCHIVED)
        .exclude(action_state__in=busy)
        .filter(Q(records_checked_at__isnull=True) | Q(records_checked_at__lt=now - REFRESH_AFTER))
        .filter(Q(records_tried_at__isnull=True) | Q(records_tried_at__lt=now - REFRESH_RETRY))
        .order_by(F("records_tried_at").asc(nulls_first=True))[:10]
    )
    for row in due:
        row.records_tried_at = now
        fields = {"records_tried_at": now}
        try:
            api = api_factory()
            _take_zone(row, api.get_zone(row.zone_id))
            _observe(row, api)
        except ApiError as exc:
            logger.warning("zone refresh failed: %s", exc.code)
            reason = exc.code
            if reason == "rate_limited":
                return
        else:
            names = ("zone_status", "name_servers", "zone_checked_at", "observed", "records_checked_at")
            fields.update({name: getattr(row, name) for name in names})
        # guard: unscoped-ok: the same row; a step queued meanwhile keeps its own result
        DomainSetup.objects.filter(pk=row.pk).exclude(action_state__in=busy).update(**fields, updated_at=now)
