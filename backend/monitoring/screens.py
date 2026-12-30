"""The platform's screens, from the agent's reports (``release.ui``, ``edtech-report/3``; design/observability.md §5.3):
what ``features.screens`` asks before a feature that needs them is turned on, and the alert when one goes off later.

**How old a report may be:** the state rule of a silent agent (``services.SILENT_STATE``, 5 minutes, §5.5): from then on
the panel shows the server as silent, and its last flags are not known any more. "In service" is ``fleet``'s
``IN_SERVICE`` (ready, or in maintenance), archived servers left out.
"""

from __future__ import annotations

from django.utils import timezone

from features.models import SCREEN_NAMES, screens_needed
from fleet.models import IN_SERVICE, Server
from notifications.models import Severity

from .models import ServerHealth
from .report_schema import screens
from .services import SCREENS_OFF, SILENT_STATE, _clear, _label, _open


def of_client(client_id) -> list[dict | None]:
    """One entry per server of the client in service: the screen flags of its newest live report, or None when it has
    none, it is too old, or it does not say (``ui: null``, or a report before ``/3``)."""
    now = timezone.now()
    # guard: unscoped-ok: a system read of one client's servers; only the flags leave this function, never a server
    servers = Server.objects.filter(client_id=client_id, status__in=IN_SERVICE, archived_at__isnull=True)
    ids = list(servers.values_list("pk", flat=True))
    # guard: unscoped-ok: the same system read
    health = {row.server_id: row for row in ServerHealth.objects.filter(server_id__in=ids)}
    return [_flags(health.get(pk), now) for pk in ids]


def _flags(health: ServerHealth | None, now) -> dict | None:
    if health is None or health.last_report_at is None or now - health.last_report_at >= SILENT_STATE:
        return None
    return screens((health.current or {}).get("detail") or {})


def watch(server: Server, detail: dict) -> None:
    """On each live report, under the caller's ``ServerHealth`` lock: a feature this server may have on
    (``features.models.features_on``: its own file, not the client's newest) needs a screen it says is off: a warning,
    never muted (as every features alert, §6.2). It closes when every screen needed is on again, or the server took a
    file without the feature. Flags that are not known change nothing."""
    needed = screens_needed(server) if server.client_id else {}
    if not needed:
        _clear(SCREENS_OFF, server.pk)
        return
    flags = screens(detail)
    if flags is None:
        return
    off = [flag for flag in needed if flags[flag] is False]
    if not off:
        _clear(SCREENS_OFF, server.pk)
        return
    names = " and ".join(SCREEN_NAMES[flag] for flag in off)
    labels = ", ".join(dict.fromkeys(label for flag in off for label in needed[flag]))
    text = (
        f"Server {_label(server)} reports {names} off, but its features file has {labels}, which needs them. "
        "Turn them on again on the server."
    )
    _open(SCREENS_OFF, Severity.WARNING, server, text, muted=False)
