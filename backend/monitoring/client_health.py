"""``GET /api/clients/<id>/health/``: the client hub's health summary and certificate state, read only, from what the
probe and the agent's reports already stored. Same permission as the fleet status pages (a server reader, through
``for_user``). Codes and times only: no alert text, probe body or report value.

``status`` (per server, and the client's worst): ``down``, ``warn`` (degraded or silent, or healthy with an open warning
or critical alert), ``unknown`` (no probe result, or a healthy one older than three probe cycles), ``maintenance``,
``healthy``; ``null`` for a client with no server in service. A certificate's ``status``: ``healthy``, ``warning``,
``critical``, ``unreadable``, ``not_checked``, ``stale`` (the daily check is older than three days); the levels are
those of the status page's TLS row."""

from __future__ import annotations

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


def summary(user, key: str, client_id, *, now: datetime | None = None) -> dict:
    """The client's servers in service (the ones the probe watches), in a fixed number of queries."""
    now = now or timezone.now()
    servers = list(
        Server.objects.for_user(user, key)
        .filter(client_id=client_id, archived_at__isnull=True, status__in=PROBED)
        .order_by("label")
    )
    ids = [server.pk for server in servers]
    healths = {row.server_id: row for row in ServerHealth.objects.for_user(user, key).filter(server_id__in=ids)}
    counts = {pk: {"critical": 0, "warning": 0} for pk in ids}
    for alert in status.open_alerts(ids):
        if alert.severity in (Severity.CRITICAL, Severity.WARNING):
            counts[alert.subject_id][alert.severity] += 1
    rows = []
    for server in servers:
        health = healths.get(server.pk)
        rows.append(
            {
                "server": {"id": str(server.pk), "label": server.label},
                "status": _status(health, counts[server.pk], server, now),
                "state": health.state if health else State.UNKNOWN,
                "last_report_at": health.last_report_at if health else None,
                "last_checked_at": health.last_probe_at if health else None,
                "alerts": counts[server.pk],
                "certificate": _certificate(health, now),
            }
        )
    certificates = [row["certificate"] for row in rows]
    return {
        "status": min((row["status"] for row in rows), key=SERVER_ORDER.index, default=None),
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
