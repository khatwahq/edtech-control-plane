"""The client's address, read the same way DRF's throttling reads it (docs/DEVELOPMENT.md, "Proxies and throttling")."""

from __future__ import annotations

import ipaddress

from django.conf import settings


def client_ip(request) -> str | None:
    """``REMOTE_ADDR`` without a proxy; behind exactly ``NUM_PROXIES`` proxies, the ``NUM_PROXIES``-th entry of
    ``X-Forwarded-For`` from the right: the one the farthest proxy wrote from its own TCP peer (1: the Caddy edge; 2,
    proxy mode: host nginx, after which the edge appends its own peer). A client cannot forge it as long as that proxy
    replaces the header instead of appending to it (SECURITY_AND_PERMISSIONS.md §2). Returns None if the value is not
    an IP address."""
    num_proxies = settings.REST_FRAMEWORK.get("NUM_PROXIES") or 0
    value = request.META.get("REMOTE_ADDR", "")
    forwarded = request.META.get("HTTP_X_FORWARDED_FOR")
    if num_proxies and forwarded:
        entries = [part.strip() for part in forwarded.split(",") if part.strip()]
        if entries:
            value = entries[-min(num_proxies, len(entries))]
    try:
        return str(ipaddress.ip_address(value))
    except ValueError:
        return None


def ip_prefix(ip: str | None) -> str:
    """IPv4 /24 or IPv6 /48 (SECURITY_AND_PERMISSIONS.md §5.4); empty when unknown."""
    if not ip:
        return ""
    address = ipaddress.ip_address(ip)
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        address = address.ipv4_mapped
    length = 24 if address.version == 4 else 48
    return str(ipaddress.ip_network(f"{address}/{length}", strict=False))


def lockout_network(ip: str | None) -> str:
    """The address that authentication failure locks and the account login throttle are keyed on: the exact IPv4
    address, or the IPv6 /64 (one host usually holds a whole /64). "unknown" when there is no valid address."""
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return "unknown"
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
        address = address.ipv4_mapped
    length = 32 if address.version == 4 else 64
    return str(ipaddress.ip_network((address, length), strict=False))
