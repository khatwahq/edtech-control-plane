"""The wizard's domain step: do the client's four names (``dns.NAMES``) point at its server?

Read only, from what Cloudflare last answered for the four names (``DomainSetup.observed``, read by the worker: once a
day, on "check" and after a write): no call to Cloudflare and no lookup here. Not read, or read more than a day ago, is
``dns_snapshot_stale``. A client with no zone on the panel's Cloudflare account is ``dns_external``: a warning, and a
person checks that the address records point at the server (whether Cloudflare is required is the owner's decision; if
it is, that warning becomes ``blocked``).

The zone and its records need ``clients.view`` or ``clients.domain.manage`` for every client (scope ``all``). A fixed
code and a status only.
"""

from __future__ import annotations

import ipaddress
from datetime import timedelta

from django.utils import timezone

from core.querysets import ALL
from fleet.models import DELIVERY_STATUSES, Client, Server
from rbac import services as rbac

from . import dns, gate
from .models import READERS, DomainSetup

OK = "ok"
BLOCKED = "blocked"
WARN = "warn"
OFF = "off"
SNAPSHOT_FRESH = timedelta(hours=24)


def _at(name: str, domain: str, address: str, content: str) -> bool:
    """Whether ``content`` sends ``name`` to the server: its address, or for ``www`` the domain itself."""
    if name == "www" and content.lower().rstrip(".") == domain:
        return True
    return dns._same("A", content, address)


def _elsewhere(contents: list[str], own: list[str], others: list[str]) -> bool:
    """Whether a record names the panel's own host, or another server (another client's, or one with its own domain)."""
    for content in contents:
        try:
            address = ipaddress.ip_address(content)
        except ValueError:
            continue
        if any(address in network for network in gate.panel_networks()):
            return True
        ours = any(dns._same("A", content, mine) for mine in own)
        if not ours and any(dns._same("A", content, theirs) for theirs in others):
            return True
    return False


def connected(setups) -> list[DomainSetup]:
    """Those of ``setups`` (each with its ``client``) whose domain the wizard's step calls ok (``dns_pointed``): an
    active zone whose four names point at the client's server. For the worker (``services.tick``), not for a reader."""
    setups = list(setups)
    servers = _servers() if setups else []
    return [setup for setup in setups if _of(setup.client, setup, servers) == ("dns_pointed", OK)]


def _servers() -> list:
    # guard: unscoped-ok: every server's address, compared with the records; no address leaves this module
    return list(Server.objects.filter(archived_at__isnull=True).exclude(status=Server.Status.DECOMMISSIONED))


def _domain(client: Client | None) -> str:
    return (client.domain or "").strip().lower().rstrip(".") if client else ""


def check(user, client_id) -> tuple[str, str]:
    return _answers([client_id], rbac.effective_permissions(user))[client_id]


def statuses(user, client_ids, held) -> dict:
    return {client_id: status for client_id, (_, status) in _answers(client_ids, held).items()}


def _answers(client_ids, held) -> dict:
    """``{client id: (code, status)}``, in a number of queries that does not depend on the number of clients."""
    # guard: unscoped-ok: the clients of onboardings the caller may read; only a code leaves this module
    clients = Client.objects.in_bulk(client_ids)
    named = [client_id for client_id in client_ids if _domain(clients.get(client_id))]
    found = dict.fromkeys(client_ids, ("domain_missing", BLOCKED))
    if not named:
        return found
    if not any(held.get(key) == ALL for key in READERS):
        return found | dict.fromkeys(named, ("hidden", OFF))
    # guard: unscoped-ok: a domain reader for every client was just checked
    setups = {(row.client_id, row.domain): row for row in DomainSetup.objects.filter(client_id__in=named)}
    setups = {client_id: setups.get((client_id, _domain(clients[client_id]))) for client_id in named}
    servers = []
    if any(setup and setup.zone_id for setup in setups.values()):
        servers = _servers()
    return found | {client_id: _of(clients[client_id], setups[client_id], servers) for client_id in named}


def _of(client: Client, setup: DomainSetup | None, servers: list) -> tuple[str, str]:
    domain = _domain(client)
    if setup is None or not setup.zone_id:
        return "dns_external", WARN

    observed = {name: setup.observed.get(name) or [] for name in dns.NAMES}
    held = {name: [record["content"] for record in records] for name, records in observed.items()}
    # a server with a domain of its own (a test server) is another server here, also when it is this client's
    mine, rest = [], []
    for server in servers:
        (mine if server.client_id == client.pk and not server.domain else rest).append(server)
    own = [server.address for server in mine if server.address]
    others = [server.address for server in rest if server.address]
    if _elsewhere([content for contents in held.values() for content in contents], own, others):
        return "dns_points_to_other_server", BLOCKED

    if setup.action_state in (DomainSetup.ActionState.QUEUED, DomainSetup.ActionState.RUNNING):
        return "dns_step_running", WARN
    if setup.action_state == DomainSetup.ActionState.FAILED:
        return "dns_step_failed", WARN
    if setup.zone_status != "active":
        return "zone_not_active", WARN
    if setup.records_checked_at is None or timezone.now() - setup.records_checked_at > SNAPSHOT_FRESH:
        return "dns_snapshot_stale", WARN
    pointed = any(
        all(held[name] and all(_at(name, domain, address, content) for content in held[name]) for name in dns.NAMES)
        for address in own
    )
    if pointed:
        if any(record["proxied"] for record in observed["api"]) and not setup.params.get("proxy_api"):
            return "dns_api_proxied", WARN  # Cloudflare's upload limit: large uploads fail
        return "dns_pointed", OK
    if not any(server.status in DELIVERY_STATUSES for server in mine):
        return "dns_waiting_for_server", WARN  # the panel writes records only for a provisioned server or later
    return "dns_records_incomplete", BLOCKED
