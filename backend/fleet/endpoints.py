"""The panel endpoints a client server holds (GAP 15, deployments.endpoints): the platform's own rules for
the two values, and the panel's own values from its settings. Pure functions, no I/O.

- ``registry_host`` (``REGISTRY_HOST`` in the app's .env): lower-case DNS labels, an optional port 1-65535, optional
  lower-case ``[a-z0-9._-]`` path segments (never ``.`` or ``..``, no trailing ``/``), at most 200 characters;
- ``hooks_base_url`` (the agent's report and monthly URLs are ``<base>/hooks/report/`` and ``<base>/hooks/monthly/``):
  ``https://`` + a DNS host + an optional port; no path, query, fragment, user or trailing ``/``; at most 200.

Copied from the platform (scripts/server/panel-endpoints.sh, v1.3.0; EDTECH_OPS.md "Panel endpoints"), so the panel
refuses before sending what the server would refuse. ``remote.actions`` builds the stdin line from them; deployments
checks the panel's own values with them when an Owner asks."""

from __future__ import annotations

import re

from django.conf import settings

VALUE_MAX = 200
_LABEL = r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?"
_DNS = rf"{_LABEL}(\.{_LABEL})*"
_PORT = r"(:[0-9]{1,5})?"
REGISTRY_HOST = re.compile(rf"{_DNS}{_PORT}(/[a-z0-9._-]+)*")
HOOKS_BASE_URL = re.compile(rf"https://{_DNS}{_PORT}")
_DOT_SEGMENT = re.compile(r"/\.\.?(/|$)")
_PORT_VALUE = re.compile(r"[1-9][0-9]{0,4}")


def _ascii(value) -> bool:
    return isinstance(value, str) and value.isascii() and value.isprintable()


def _port_ok(host: str) -> bool:
    """``host[:port]``: no port, or 1-65535 written without a leading zero (the platform's ``valid_port``)."""
    if ":" not in host:
        return True
    port = host.rsplit(":", 1)[1]
    return bool(_PORT_VALUE.fullmatch(port)) and int(port) <= 65535


def registry_host_ok(value) -> bool:
    return (
        _ascii(value)
        and len(value) <= VALUE_MAX
        and bool(REGISTRY_HOST.fullmatch(value))
        and not _DOT_SEGMENT.search(value)
        and _port_ok(value.split("/", 1)[0])
    )


def hooks_base_url_ok(value) -> bool:
    return (
        _ascii(value)
        and len(value) <= VALUE_MAX
        and bool(HOOKS_BASE_URL.fullmatch(value))
        and _port_ok(value.removeprefix("https://"))
    )


def configured() -> tuple[str, str]:
    """The panel's own values (``PANEL_REGISTRY_HOST``, ``PANEL_HOOKS_BASE_URL``) as set, unchecked; "" when unset."""
    registry = str(getattr(settings, "PANEL_REGISTRY_HOST", "") or "").strip()
    hooks = str(getattr(settings, "PANEL_HOOKS_BASE_URL", "") or "").strip()
    return registry, hooks


def problem() -> str:
    """Why the panel's own values cannot be sent: ``not_configured``, ``invalid_registry_host``,
    ``invalid_hooks_base_url``; "" when both are set and valid."""
    registry, hooks = configured()
    if not registry or not hooks:
        return "not_configured"
    if not registry_host_ok(registry):
        return "invalid_registry_host"
    if not hooks_base_url_ok(hooks):
        return "invalid_hooks_base_url"
    return ""
