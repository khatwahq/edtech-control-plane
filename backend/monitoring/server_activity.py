"""The Server page's activity feed: the audit log's events about one server, and its reported backup runs.

Permission as the audit page (``audit.view``; scope ``own`` shows the events the reader did) plus a server reader.
Each item is a code and whitelisted values for the panel to word: never free text, an address or an address of a
caller. An event is about the server when it targets it, when an alert event names it or its alert is the server's (an
acknowledgement names the alert only), or when a deployment event's details name it.
"""

from __future__ import annotations

from django.db.models import CharField, Q
from django.db.models.functions import Cast

from audit import services as audit
from fleet.models import Server
from notifications.models import Alert, Subject

from .models import BackupRun

PERMISSION = "audit.view"
FILTERS = ("all", "deploy", "access", "backup")
PAGE, LAST_PAGE = 20, 50
# the detail values that are ids, tags, fixed words or numbers (audit.catalog holds no free text)
PARAMS = ("tag", "kind", "severity", "state", "result", "stage", "fields", "job_id")
_ACCESS = (
    "server.host_key", "server.ssh_key", "server.prepare", "remote.bootstrap", "remote.prepare", "report_token.",
)  # fmt: skip


def _category(action: str) -> str:
    if action.startswith("deployment."):
        return "deploy"
    return "access" if action.startswith(_ACCESS) else "other"


def _events(user, server: Server, chosen: str):
    pk = str(server.pk)
    # guard: unscoped-ok: ids only, to find the audit events of this server's alerts; the reader's own events rule holds
    alerts = Alert.objects.filter(subject_type=Subject.SERVER, subject_id=server.pk).annotate(
        ref=Cast("pk", CharField())
    )
    about = (
        Q(target_type="server", target_id=pk)
        | Q(action__startswith="alert.", details__subject_id=pk)
        | Q(action="alert.acknowledged", target_type="alert", target_id__in=alerts.values("ref"))
        | Q(action__startswith="deployment.", details__server_id=pk)
    )
    rows = audit.visible_events(user).filter(about)
    if chosen == "deploy":
        rows = rows.filter(action__startswith="deployment.")
    elif chosen == "access":
        prefixes = Q()
        for prefix in _ACCESS:
            prefixes |= Q(action__startswith=prefix)
        rows = rows.filter(prefixes)
    return rows


def _event(row) -> dict:
    params = {name: row.details[name] for name in PARAMS if name in row.details}
    if row.target_type == "deployment":
        params["deployment_id"] = row.target_id
    return {
        "at": row.created_at.isoformat(),
        "code": row.action,
        "category": _category(row.action),
        "outcome": row.outcome,
        "actor": row.actor_label,
        "params": params,
    }


def _run(run: BackupRun) -> dict:
    return {
        "at": run.stamp.isoformat(),
        "code": "backup.finished",
        "category": "backup",
        "outcome": "success" if run.ok else "refused",
        "actor": None,
        "params": {"kind": run.kind, "ok": run.ok, "size_bytes": run.size_bytes},
    }


def activity(user, key: str, server: Server, *, chosen: str, page: int) -> dict:
    """Newest first. Each source gives its newest ``page * PAGE + 1`` rows; the two are merged and cut. The feed ends
    at ``LAST_PAGE``: ``ended_early`` says that there are older ones, which the audit page has."""
    wanted = page * PAGE + 1
    items = []
    if chosen != "backup":
        for row in _events(user, server, chosen).order_by("-created_at", "-seq")[:wanted]:
            items.append((row.created_at, _event(row)))
    if chosen in ("all", "backup"):
        runs = BackupRun.objects.for_user(user, key).filter(server=server)
        items += [(run.stamp, _run(run)) for run in runs.order_by("-stamp", "kind")[:wanted]]
    items.sort(key=lambda item: item[0], reverse=True)
    return {
        "results": [data for _, data in items[(page - 1) * PAGE : page * PAGE]],
        "page": page,
        "has_more": len(items) > page * PAGE and page < LAST_PAGE,
        "ended_early": len(items) > page * PAGE and page >= LAST_PAGE,
        "page_size": PAGE,
    }
