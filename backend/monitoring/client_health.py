"""``GET /api/clients/<id>/health/``: the client hub's health summary and certificate state, read only, from what the
probe and the agent's reports already stored. Same permission as the fleet status pages (a server reader, through
``for_user``). Codes and times only: no alert text, probe body or report value.

``status`` (per server, and the client's worst): ``down``, ``warn`` (degraded or silent, or healthy with an open warning
or critical alert), ``unknown`` (no probe result, or a healthy one older than three probe cycles), ``maintenance``,
``healthy``; ``null`` for a client with no server in service. A certificate's ``status``: ``healthy``, ``warning``,
``critical``, ``unreadable``, ``not_checked``, ``stale`` (the daily check is older than three days); the levels are
those of the status page's TLS row."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime

from django.utils import timezone
from rest_framework.exceptions import NotFound
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from fleet.models import SERVER_READERS, Client, Server
from notifications.models import Severity

from . import status
from .models import ServerHealth, State
from .services import PROBED
from .views import _Holds, _reader_key

# worst first
SERVER_ORDER = ("down", "warn", "unknown", "maintenance", "healthy")
CERT_ORDER = ("critical", "unreadable", "warning", "stale", "not_checked", "healthy")


def _status(health: ServerHealth | None, alerts: dict, server: Server, now: datetime) -> str:
    if server.status == Server.Status.MAINTENANCE:
        return "maintenance"
    state = health.state if health else State.UNKNOWN
    if state == State.DOWN:
        return "down"
    if state in (State.DEGRADED, State.SILENT) or alerts["critical"] or alerts["warning"]:
        return "warn"
    if state == State.OK and status.fresh(health.last_probe_at, status.PROBE_EVERY, now):
        return "healthy"
    return "unknown"


def _certificate(health: ServerHealth | None, now: datetime) -> dict:
    data = {"status": "not_checked", "expires_at": None, "days_left": None, "checked_at": None, "error": None,
            "missing_names": []}  # fmt: skip
    if health is None or health.tls_checked_at is None:
        return data
    data["checked_at"] = health.tls_checked_at
    if health.tls_error or health.tls_not_after is None:
        level, data["error"] = "unreadable", health.tls_error or "unknown"
    else:
        days = (health.tls_not_after - now).total_seconds() / 86400
        data.update(expires_at=health.tls_not_after, days_left=max(0, int(days)), missing_names=health.tls_missing)
        if days < status.TLS_CRITICAL_DAYS:
            level = "critical"
        elif days < status.TLS_WARNING_DAYS or health.tls_missing:
            level = "warning"
        else:
            level = "healthy"
    data["status"] = level if status.fresh(health.tls_checked_at, status.TLS_EVERY, now) else "stale"
    return data


def _read(user, key: str, servers, now: datetime) -> list[tuple]:
    """``(server, health, open alert counts, status)`` for each of ``servers`` in service (the ones the probe watches),
    in a fixed number of queries: the one place a server's status is decided, for one client or for all."""
    found = list(servers.filter(archived_at__isnull=True, status__in=PROBED).order_by("label"))
    ids = [server.pk for server in found]
    healths = {row.server_id: row for row in ServerHealth.objects.for_user(user, key).filter(server_id__in=ids)}
    counts = {pk: {"critical": 0, "warning": 0} for pk in ids}
    for alert in status.open_alerts(ids):
        if alert.severity in (Severity.CRITICAL, Severity.WARNING):
            counts[alert.subject_id][alert.severity] += 1
    return [
        (
            server,
            healths.get(server.pk),
            counts[server.pk],
            _status(healths.get(server.pk), counts[server.pk], server, now),
        )
        for server in found
    ]


def _worst(statuses) -> str | None:
    return min(statuses, key=SERVER_ORDER.index, default=None)


def client_states(user, key: str, client_ids=None, *, now: datetime | None = None) -> dict:
    """``{client id: {"status", "running", "source", "versions"}}`` for the clients (``client_ids``, or every one) that
    have a server in service: the ``status`` of ``summary``, and the version its servers run (``running_version``).
    ``versions`` lists each different one; ``running`` is the only one, null when there are several or none.
    ``source`` is ``reported`` only when every server that gives ``running`` reported it, else ``recorded``."""
    now = now or timezone.now()
    servers = Server.objects.for_user(user, key).filter(client_id__isnull=False).select_related("installed_release")
    if client_ids is not None:
        servers = servers.filter(client_id__in=client_ids)
    grouped: dict = defaultdict(list)
    for server, health, _alerts, state in _read(user, key, servers, now):
        grouped[server.client_id].append((state, *status.running_version(server, health)))
    answer = {}
    for client_id, rows in grouped.items():
        versions = sorted({version for _state, version, _source in rows if version})
        sources = {source for _state, _version, source in rows if source}
        one = len(versions) == 1
        answer[client_id] = {
            "status": _worst(state for state, _version, _source in rows),
            "running": versions[0] if one else None,
            "source": ("reported" if sources == {"reported"} else "recorded") if one else None,
            "versions": versions,
        }
    return answer


def summary(user, key: str, client_id, *, now: datetime | None = None) -> dict:
    """The client's servers in service, in a fixed number of queries."""
    now = now or timezone.now()
    rows = []
    for server, health, alerts, state in _read(
        user, key, Server.objects.for_user(user, key).filter(client_id=client_id), now
    ):
        rows.append(
            {
                "server": {"id": str(server.pk), "label": server.label},
                "status": state,
                "state": health.state if health else State.UNKNOWN,
                "last_report_at": health.last_report_at if health else None,
                "last_checked_at": health.last_probe_at if health else None,
                "alerts": alerts,
                "certificate": _certificate(health, now),
            }
        )
    certificates = [row["certificate"] for row in rows]
    return {
        "status": _worst(row["status"] for row in rows),
        "last_report_at": max((row["last_report_at"] for row in rows if row["last_report_at"]), default=None),
        "last_checked_at": max((row["last_checked_at"] for row in rows if row["last_checked_at"]), default=None),
        # the worst one; among equals the one that expires first
        "certificate": min(
            certificates,
            key=lambda c: (CERT_ORDER.index(c["status"]), c["expires_at"] is None, c["expires_at"] or now),
            default=None,
        ),
        "servers": rows,
    }


class ClientHealthView(APIView):
    http_method_names = ["get", "head", "options"]

    def get_permissions(self):
        return [IsAuthenticated(), _Holds(*SERVER_READERS)]

    def get(self, request, pk):
        key = _reader_key(request.user)
        if not Client.choices.for_user(request.user, key).filter(pk=pk).exists():
            raise NotFound
        return Response(summary(request.user, key, pk))
