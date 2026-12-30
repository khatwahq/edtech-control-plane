"""The real-IP gate (decision 50): may this server's domain be PROXIED by Cloudflare? Fails closed.

Behind Cloudflare every request reaches the server from a Cloudflare address. Unless the server's host nginx takes the
visitor's address from ``CF-Connecting-IP``, trusting only Cloudflare's ranges, the platform's rate limit counts every
visitor as one and blocks them all. The platform ships that in ``deploy/nginx/rate-limit.conf``, but **a deploy does
not touch host nginx** (only a server's preparation installs it), so the version alone proves nothing. All of these
must hold:

1. ``CLOUDFLARE_MIN_RELEASE`` is set (the first platform release that carries the file);
2. the server's agent reported, recently, a deployed version at or above it;
3. an Owner confirmed, for this server at this address, that the file is installed in host nginx and reloaded.

And the server is not the panel's own host: the panel's host must never gain ``real_ip`` directives
(deploy/RUNBOOK-shared-server.md).
"""

from __future__ import annotations

import ipaddress
import re
from datetime import timedelta
from urllib.parse import urlsplit

from django.conf import settings
from django.utils import timezone

from fleet.models import DELIVERY_STATUSES, Server
from monitoring.models import ServerHealth

FRESH = timedelta(minutes=15)
_VERSION = re.compile(r"v(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)")

MESSAGES = {
    "server_unknown": "Choose one of this client's servers, with its address and host key confirmed. "
    "A server that is not prepared yet "
    "cannot take the domain while another of the client's servers is in use.",
    "server_address": "The server has no public IP address on record.",
    "panel_host": "This server is the panel's own host, which must never take real_ip directives.",
    "min_release_unset": "The first platform release with the Cloudflare real-IP file is not set "
    "(CLOUDFLARE_MIN_RELEASE).",
    "version_unknown": "The server's agent has not reported a deployed version recently.",
    "release_too_old": "The server runs a release without the Cloudflare real-IP file.",
    "real_ip_unconfirmed": "An Owner has not confirmed that this server's nginx takes the visitor's address from "
    "CF-Connecting-IP.",
}


def semver(tag: str) -> tuple[int, ...] | None:
    match = _VERSION.fullmatch(tag or "")
    return tuple(int(part) for part in match.groups()) if match else None


def address_of(server: Server):
    try:
        address = ipaddress.ip_address(server.address)
    except ValueError:
        return None
    return address if address.is_global else None


# A server the panel may point a client's DNS records to: one that was set up, or a planned one whose address and host
# key are confirmed. "Prepare server" asks Let's Encrypt for the certificate, which needs the records first.
def records_ready(server: Server) -> bool:
    confirmed = bool(server.address and server.ssh_host_key_fingerprint)
    return server.status in DELIVERY_STATUSES or (server.status == Server.Status.PLANNED and confirmed)


def server_of(client, server_id) -> Server | None:
    # guard: unscoped-ok: the caller has checked the permission; one named server of this client
    servers = Server.objects.filter(client_id=client.pk, archived_at__isnull=True)
    server = servers.filter(pk=server_id).first()
    if server is None or not records_ready(server):
        return None
    # A planned server has nothing on it yet: the domain never moves to it from a server that is set up.
    if server.status == Server.Status.PLANNED and servers.filter(status__in=DELIVERY_STATUSES).exists():
        return None
    return server


def panel_networks() -> list:
    """The panel host's own public addresses; an unreadable entry makes the whole list unusable (empty)."""
    try:
        return [ipaddress.ip_network(item, strict=False) for item in settings.CLOUDFLARE_PANEL_ADDRESSES]
    except ValueError:
        return []


def panel_hosts() -> set[str]:
    urls = (settings.PUBLIC_BASE_URL, settings.PANEL_HOOKS_BASE_URL, "https://" + settings.PANEL_REGISTRY_HOST)
    return {urlsplit(url).hostname for url in urls if urlsplit(url).hostname}


def deployed_version(server_id) -> str:
    # guard: unscoped-ok: a system read of the server's last report
    health = ServerHealth.objects.filter(server_id=server_id).values("current", "last_report_at").first()
    if not health or not health["last_report_at"] or timezone.now() - health["last_report_at"] > FRESH:
        return ""
    try:
        version = health["current"]["detail"]["release"]["version"]
    except (KeyError, TypeError):
        return ""
    return version if isinstance(version, str) and semver(version) else ""


def blockers(setup, server: Server | None) -> list[str]:
    """Why the server's records may not be proxied; empty when they may."""
    if server is None:
        return ["server_unknown"]
    found = []
    address = address_of(server)
    networks = panel_networks()
    if address is None:
        found.append("server_address")
    elif not networks or any(address in network for network in networks):
        found.append("panel_host")
    minimum = semver(settings.CLOUDFLARE_MIN_RELEASE)
    version = semver(deployed_version(server.pk))
    if minimum is None:
        found.append("min_release_unset")
    elif version is None:
        found.append("version_unknown")
    elif version < minimum:
        found.append("release_too_old")
    if setup is None or setup.real_ip_server_id != server.pk or setup.real_ip_address != server.address:
        found.append("real_ip_unconfirmed")
    return found
