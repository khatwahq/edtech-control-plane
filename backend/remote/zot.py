"""The login check against the image registry's INTERNAL address (decision 34; design/registry.md §3): the only
network code of the registry writer, and one of the modules the network guards allow (tests/guards/scanners.py).

It asks Zot one thing: does ``GET /v2/`` with these Basic credentials answer 200 (accepted) or 401 (refused)? It
connects only to ``REGISTRY_INTERNAL_URL``, which must be plain ``http://`` to a compose service name (one DNS label,
like ``zot``) or to loopback: an internal service of the deployment, not an outbound destination (decision 18). No
redirect is followed, no proxy is used, nothing is read beyond the status. The password is in the Authorization header
of that one request and nowhere else: never logged, never in an exception.
"""

from __future__ import annotations

import base64
import http.client
import ipaddress
import re
from urllib.parse import urlsplit

from django.conf import settings

TIMEOUT = 5
_SERVICE = re.compile(r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?")  # one DNS label: a compose service name


class ZotUnavailable(Exception):
    """No answer, or an answer that is neither 200 nor 401. Carries a fixed reason only."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def _internal(host: str) -> bool:
    if _SERVICE.fullmatch(host):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def endpoint() -> tuple[str, int]:
    """The internal host and port from ``REGISTRY_INTERNAL_URL``, checked; ``ZotUnavailable("not_configured")`` or
    ``("not_internal")`` otherwise."""
    url = getattr(settings, "REGISTRY_INTERNAL_URL", "") or ""
    if not url:
        raise ZotUnavailable("not_configured")
    try:
        parts = urlsplit(url)
        port = parts.port or 80
    except ValueError:
        raise ZotUnavailable("not_internal") from None
    host = parts.hostname or ""
    if (
        parts.scheme != "http"
        or parts.username is not None
        or parts.path not in ("", "/")
        or parts.query
        or parts.fragment
        or not _internal(host)
    ):
        raise ZotUnavailable("not_internal")
    return host, port


def login(username: str, password: bytes) -> bool:
    """True when Zot accepts the credentials on ``/v2/``, False when it refuses them (401)."""
    host, port = endpoint()
    token = base64.b64encode(username.encode("ascii") + b":" + password).decode("ascii")
    connection = http.client.HTTPConnection(host, port, timeout=TIMEOUT)
    try:
        connection.request("GET", "/v2/", headers={"Authorization": f"Basic {token}", "Connection": "close"})
        status = connection.getresponse().status
    except (OSError, http.client.HTTPException):
        raise ZotUnavailable("unreachable") from None
    finally:
        connection.close()
        del token
    if status == 200:
        return True
    if status == 401:
        return False
    raise ZotUnavailable(f"status_{status}")
