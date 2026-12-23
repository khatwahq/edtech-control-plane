"""The wizard's domain step: do the client's four names (``dns.NAMES``) point at its server?

Read only, from what the panel stored at its last Cloudflare step (the DNS plan and the records it wrote): no call to
Cloudflare and no lookup, so a change made at Cloudflare since is not seen; a zone last read more than a day ago is
``dns_snapshot_stale`` (the panel polls only zones that are not active yet, so an active one needs its "check" step). A
client with no zone on the panel's Cloudflare account is ``dns_external``: a warning, and a person checks that the
address records point at the server (whether Cloudflare is required is the owner's decision; if it is, that warning
becomes ``blocked``).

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
from .models import READERS, DomainRecord, DomainSetup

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


def _held(setup: DomainSetup, name: str, planned: dict, written: dict) -> list[str]:
    """What ``name`` holds, as far as the panel last saw: the contents of its address records."""
    record = written.get(dns.fqdn(name, setup.domain))
    stored = [record.content] if record is not None else []
    item = planned.get(name)
    if item is None:
        return stored
    if item["action"] == dns.KEEP:  # already right when last read: the panel wrote nothing
        return [item["content"]]
    if item["action"] in (dns.CREATE, dns.UPDATE):
        return stored
    # somebody else's record: the panel's write only if the person confirmed exactly it, else what was found there
    if item["action"] == dns.CONFIRM and item["ref"] in (setup.params.get("confirm") or []) and stored:
        return stored
    return [found["content"] for found in item.get("current", [])]


def _elsewhere(contents: list[str], own: list[str], others: list[str]) -> bool:
    """Whether a record names the panel's own host, or another client's server."""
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


def _api_proxied(setup: DomainSetup, planned: dict, written: dict) -> bool:
    record = written.get(dns.fqdn("api", setup.domain))
    item = planned.get("api")
    if item is not None and item["action"] == dns.KEEP:
        return bool(item.get("proxied"))
    return record is not None and record.proxied


def check(user, client_id) -> tuple[str, str]:
    # guard: unscoped-ok: the client of an onboarding the caller may read; only a code leaves this module
    client = Client.objects.filter(pk=client_id).first()
    domain = (client.domain or "").strip().lower().rstrip(".") if client else ""
    if not domain:
        return "domain_missing", BLOCKED
    permissions = rbac.effective_permissions(user)
    if not any(permissions.get(key) == ALL for key in READERS):
        return "hidden", OFF
    # guard: unscoped-ok: a domain reader for every client was just checked
    setup = DomainSetup.objects.filter(client_id=client_id, domain=domain).first()
    if setup is None or not setup.zone_id:
        return "dns_external", WARN

    planned = {item["key"]: item for item in setup.plan}
    # guard: unscoped-ok: the panel's own rows of a setup the caller may read
    written = {record.name: record for record in DomainRecord.objects.filter(setup=setup)}
    held = {name: _held(setup, name, planned, written) for name in dns.NAMES}
    # guard: unscoped-ok: every server's address, compared with the records; no address leaves this module
    servers = Server.objects.filter(archived_at__isnull=True).exclude(status=Server.Status.DECOMMISSIONED)
    servers = list(servers)
    mine = [server for server in servers if server.client_id == client.pk]
    own = [server.address for server in mine if server.address]
    others = [server.address for server in servers if server.client_id != client.pk and server.address]
    if _elsewhere([content for contents in held.values() for content in contents], own, others):
        return "dns_points_to_other_server", BLOCKED

    if setup.action_state in (DomainSetup.ActionState.QUEUED, DomainSetup.ActionState.RUNNING):
        return "dns_step_running", WARN
    if setup.action_state == DomainSetup.ActionState.FAILED:
        return "dns_step_failed", WARN
    if setup.zone_status != "active":
        return "zone_not_active", WARN
    if setup.zone_checked_at is None or timezone.now() - setup.zone_checked_at > SNAPSHOT_FRESH:
        return "dns_snapshot_stale", WARN
    pointed = any(
        all(held[name] and all(_at(name, domain, address, content) for content in held[name]) for name in dns.NAMES)
        for address in own
    )
    if pointed:
        if _api_proxied(setup, planned, written) and not setup.params.get("proxy_api"):
            return "dns_api_proxied", WARN  # Cloudflare's upload limit: large uploads fail
        return "dns_pointed", OK
    if not any(server.status in DELIVERY_STATUSES for server in mine):
        return "dns_waiting_for_server", WARN  # the panel writes records only for a provisioned server or later
    return "dns_records_incomplete", BLOCKED
