"""The pre-checks of a deployment (design/phase-3.md §5.1 step 2, WORKFLOWS.md §2.2), run when it is requested, when
it is confirmed, when the run is asked for, and again in the ssh-worker before it connects (ARCHITECTURE.md §3).
Each refusal has a stable code (``CheckRefused``); nothing is created or run.

| code | check |
| --- | --- |
| ``client_archived``, ``client_suspended``, ``support_ended_policy_stop`` | may receive updates (decision 23) |
| ``permission_denied`` (403) | ``deploy.uat``, or ``deploy.live`` for a live client |
| ``live_gate_closed`` | a live client that did not go live through the audited transition (``went_live_at``;
PHASES.md, "Gate: first live client"; decision 55) |
| ``reconcile_needs_live_deploy`` | a reconcile for a live client of a deployment that had no live approval (it started
while the client was UAT) |
| ``release_not_signed`` | a live client, and the panel did not verify the release's signed ``release.json`` |
| ``release_not_available`` | the release is withdrawn, alerted, a pre-release, or its tag is not ``vX.Y.Z`` |
| ``release_not_mirrored`` | its images are not in the panel's registry (``mirror_state`` is not ``mirrored``) |
| ``release_not_built_for_client`` | no mirrored backend, frontend or dashboard image of it for this client |
| ``above_pin`` | above the client's pinned release (decision 7) |
| ``server_not_of_client``, ``server_archived``, ``server_state`` | the server is the client's, in service |
| ``host_key_not_pinned``, ``host_hold``, ``no_ssh_key`` | the channel can be used (decision 25, §2.1) |
| ``version_unknown`` | a ``ready`` server with no known version (record what it runs first) |
| ``same_version``, ``downgrade`` | not older than or equal to what runs (deploy.sh has no downgrade guard: P5); the one
same-version deploy let through is a rebuild to deliver (``rebuild_due``, below) |
| ``server_down`` | an update while the outside probe says the server is down |
| ``backup_stale`` | an update with no ok nightly backup in 26 h (unless the agent is new, or absent: warned, below) |
| ``features_file_not_confirmed`` | the release gates modules and the client has no confirmed file with 10+ days left |
| ``owner_required`` (403) | a first gated deploy (``first_gated``) is asked for by someone who is not an Owner |
| ``first_gated_not_needed`` | a first gated deploy of a release that gates no module: a plain first deploy does |
| ``not_fresh`` | a first gated deploy to a server that is not fresh (``fresh_server``), or not of kind ``first`` |
| ``first_gated_file_not_shippable`` | its file is not the client's shippable file (``shippable_file``) |
| ``mac_file_not_needed`` | ``mac_features_file`` for a release that gates no module, or with a confirmed file |
| ``not_adopted`` | ``mac_features_file`` for a server not adopted on a release below v1.3.0, or not ``first`` |
| ``client_busy``, ``server_busy`` | another active client job; a deployment, delivery, prepare or panel-endpoints job
of the server (GAP 15) |

No staging gate (decision 39, amending decision 3): a customer client is deployed to directly, with no verified
deployment of the release on an internal client first. Testing on an internal client is our own practice.

**Warnings** (``warnings``, ``server_warnings``) let a deployment go ahead and are shown before it is requested:
``backup_unverified_no_agent``, a server without the monitoring agent (no ``ServerHealth`` row, or one with no
``first_report_at``: the agent never reported, so no ``BackupRun`` can exist). An update to it is not refused
``backup_stale`` (a first deploy never checks the probe or the backup). For both kinds the deploy dialog shows the
warning and the run's ``deployment.started`` event records it (``backup_unverified_no_agent``); deploy.sh takes its own
backup before it changes anything. An update to a server with the agent and no fresh backup is still refused, and an
update to a down server too. A reconcile never checks the backup (below) and carries no warning.

A reconcile re-run (``check_reconcile``) runs the client, person, release (pin included) and server checks, and for a
live client refuses one whose original deployment had no live approval.

**The first gated deploy** (GAP 11b, docs/design/first-gated-deploy.md §3-§5). A release that gates modules needs a
confirmed features file, and only a server running a release can confirm one. So an Owner may ship the client's
signed file with the **first** deploy of a **fresh** server (``first_gated``): the features row is then replaced by
``owner_required``, ``first_gated_not_needed``, ``not_fresh`` and ``first_gated_file_not_shippable``. Never for an
``update`` or a ``reconcile``.
Fresh (``fresh_server``, fail closed): the server is ``provisioned`` with no installed release; its agent's last report
has no ``release`` key at all (a version, junk or a ``features`` block all count); it was not adopted with a running
app (prepare-server.md §9); none of its deployments ever reached
``running`` and none of its deliveries ever reached the installer. The fourth signal is the server's own: the
dry-run's result line (``exitmap.fresh_dry_run``), checked by the engine when the dry-run ends.

**The first deploy of an adopted server below v1.3.0** (``mac_features_file``, prepare-server.md §9). Its release cannot
confirm a features file to the panel, and its key cannot move to the panel's before that deploy. So an Owner may say
that the Mac-signed file is installed on it. Only the panel's row is replaced: deploy.sh still reads the real file with
the new release's own code and refuses (exit 15) when a module that has data would go off.

**A rebuild to deliver** (GAP 8b; platform PR #205, its DEPLOY_SCRIPT.md "Same version, new signed images"). After an
Owner accepts a client's rebuild, the release's pair names the new frontend and dashboard digests, and a server that
already runs that version takes them only from a deploy of the same version. So ``same_version`` lets it through when
``rebuild_due``: the client has an accepted rebuild of the release newer than the start of the server's last deploy of
it that delivered images (``deployed`` or ``updated_images``, then ``verified`` or ``degraded``). The engine then needs
the dry-run to say images will change (a non-empty ``changed_services``) and records a real run's ``unchanged`` as not
delivered (``deployments.services``).

Not checkable yet, so not checked here (deploy.sh checks them itself): the migration gate (no ``ReleaseMigration``
rows: deploy.sh's gate is the line, exit 13) and the server files (no ``ServerFileSet``: P3/P4).
"""

from __future__ import annotations

from datetime import timedelta

from django.db.models import Q
from django.utils import timezone

from features import services as features
from features.models import FeatureFile, MacRotation, RotationFile, SigningKey
from fleet import services as fleet
from fleet.models import DELIVERY_STATUSES, Client, Server, ServerCredential
from monitoring.models import BackupRun, ServerHealth
from releases import services as releases
from releases.models import MirrorState, Release, ReleaseRebuild

from .exceptions import CheckRefused, Forbidden
from .exitmap import VERSION
from .models import DemoPurgeServer, DeployJob, Deployment, EndpointsJob, FeatureDelivery, ServerPrepare

UAT, LIVE = "deploy.uat", "deploy.live"
IN_SERVICE = DELIVERY_STATUSES  # provisioned, ready, maintenance (fleet.models: one set, shared with the signer)
BACKUP_FRESH = timedelta(hours=26)
FEATURES_DAYS = 10

_MESSAGES = {
    "live_gate_closed": "This client is marked live without the audited go-live record, so it cannot be deployed to.",
    "reconcile_needs_live_deploy": "This deployment started before the client went live and had no live approval, so "
    "it cannot be re-run. Finish it by hand (BREAK_GLASS.md §3) and request a new live deployment.",
    "release_not_signed": "A live client only receives a release whose signed release.json the panel verified.",
    "server_release_unverified": "The server did not confirm that it checked the signed release: pin the release key "
    "on it (edtech-ops setup) before deploying to a live client.",
    "approver_required": "Another person with deploy.approve must approve this; only an Owner may deploy alone, when "
    "nobody else is eligible or with a written reason.",
    "release_not_mirrored": "This release is not in the panel's registry yet: mirror it first.",
    "backup_stale": "The server has no ok nightly backup in the last 26 hours.",
    "features_file_not_confirmed": "This release gates modules and the client has no confirmed features file with "
    "10 or more days left.",
    "first_gated_not_needed": "This release gates no module, so its first deploy needs no features file: request a "
    "plain deployment.",
    "not_fresh": "This server is not fresh: it runs, ran or was sent a release or a features file. A first deploy with "
    "a features file is only for a server that has never run a release. Use the normal deploy; the features file is "
    "then delivered as usual.",
    "mac_file_not_needed": "This deployment needs no such statement: request a plain deployment.",
    "not_adopted": "Only the first deploy of a server that the panel took over on a release before v1.3.0 may go ahead "
    "with its Mac-signed features file.",
    "first_gated_file_not_shippable": "The client has no features file that can ship with a first deploy: its newest "
    "file must be signed by the active key, not failed, superseded or a key rotation's, not a suspension, with 10 or "
    "more days left.",
    # features delivery (PR 3h, deployments.delivery)
    "nothing_to_deliver": "Every server of this client in service has confirmed this file already.",
    "file_not_current": "Only the client's newest signed file can be delivered, and not one that failed.",
    "rotation_pair_not_deliverable": "This file goes with a key rotation, and delivering a rotation is not built yet.",
    # GAP 7: a Mac rotation's paired file goes only with its rotation, by features rotate
    "rotation_pair_needs_rotate": "This file goes with the move to the panel's key: it is sent only together with its "
    "rotation file.",
    "rotation_not_deliverable": "This key move is not waiting for its delivery: it was confirmed, failed or cancelled.",
    "rotation_expired": "The Mac-signed rotation has expired: sign a new one on the Mac and upload it.",
    "no_server": "This client has no server in service to deliver to.",
    "server_has_no_release": "This server has never run a release, so its installer cannot verify a features file. "
    "Its first deploy ships the file (an Owner's first deploy with features file).",
}

# A warning lets the deployment go ahead; the deploy dialog shows its text (frontend deployments/codes.ts WARNING_TEXT)
WARNINGS = {
    "backup_unverified_no_agent": "This server has no monitoring agent yet, so the panel cannot see its nightly "
    "backups. deploy.sh takes its own backup before it changes anything.",
}
BACKUP_UNVERIFIED = "backup_unverified_no_agent"


def refuse(code: str):
    raise CheckRefused(_MESSAGES.get(code, f"Refused by the pre-checks: {code.replace('_', ' ')}."), code)


def semver(tag: str | None) -> tuple[int, int, int] | None:
    if not tag or not VERSION.fullmatch(tag):
        return None
    return tuple(int(part) for part in tag[1:].split("."))


def permission_for(client: Client) -> str:
    return LIVE if client.stage == Client.Stage.LIVE else UAT


def reported_version(server_id) -> str:
    return reported_versions([server_id]).get(server_id, "")


def reported_versions(server_ids) -> dict:
    """``{server id: version}`` for the servers with a report, in one query."""
    # guard: unscoped-ok: a system read of the servers' last reports, for the pre-checks, verify and the wizard
    rows = ServerHealth.objects.filter(server_id__in=server_ids).values_list("server_id", "current")
    return {server_id: _version_in(current) for server_id, current in rows}


def _version_in(current) -> str:
    detail = current.get("detail") if isinstance(current, dict) else None
    release = detail.get("release") if isinstance(detail, dict) else None
    version = release.get("version") if isinstance(release, dict) else None
    return version if isinstance(version, str) and semver(version) else ""


def known_version(server: Server, reported: str | None = None) -> str:
    """The highest version the panel knows runs on the server: its record, or what the agent last reported
    (``reported``, when the caller already read it)."""
    recorded = server.installed_release.tag if server.installed_release_id else ""
    versions = [v for v in (recorded, reported_version(server.pk) if reported is None else reported) if semver(v)]
    return max(versions, key=semver, default="")


def check_person(permissions: dict, client: Client) -> None:
    key = permission_for(client)
    if key not in permissions:
        raise Forbidden(f"You need the {key} permission.", "permission_denied")
    if key == LIVE and client.went_live_at is None:
        refuse("live_gate_closed")


def _check_client(client: Client) -> None:
    if client.status == Client.Status.ARCHIVED:
        refuse("client_archived")
    eligibility = fleet.update_eligibility(client)
    if not eligibility.allowed:
        refuse(eligibility.reason)


def _check_release(client: Client, release: Release) -> None:
    code = releases.release_refusal(release, live=client.stage == Client.Stage.LIVE)  # the releases list's rule too
    if code:
        refuse(code)
    if not releases.built_for(releases.mirrored_images([release.pk])[release.pk], client.pk):
        refuse(releases.NOT_BUILT)
    pin = client.pinned_release.tag if client.pinned_release_id else None
    if pin is not None and (semver(pin) is None or semver(release.tag) > semver(pin)):
        refuse("above_pin")


def _check_server(client: Client, server: Server) -> None:
    if server.client_id != client.pk:
        refuse("server_not_of_client")
    if server.archived_at is not None or server.status == Server.Status.DECOMMISSIONED:
        refuse("server_archived")
    if server.status not in IN_SERVICE or not server.address:
        refuse("server_state")
    if not server.ssh_host_key_fingerprint:
        refuse("host_key_not_pinned")
    if fleet.host_hold_active(server):
        refuse("host_hold")
    if fleet.active_ssh_key(server.pk, ServerCredential.Kind.SSH_EDTECH_OPS) is None:
        refuse("no_ssh_key")


def check_channel(client: Client, server: Server) -> None:
    """The server checks (the client's, in service) and the channel's (pin, hold, key): also a features delivery's."""
    _check_server(client, server)


def _has_agent(health: ServerHealth | None) -> bool:
    """The agent has reported at least once: only its reports set ``first_report_at`` and write ``BackupRun`` rows
    (monitoring.ingest). A health row the outside probe made alone has none."""
    return health is not None and health.first_report_at is not None


def warnings(server: Server) -> list[str]:
    """The warnings of a new deployment (kind ``first`` or ``update``) to ``server``: codes of ``WARNINGS``."""
    # guard: unscoped-ok: the server's health row, read for the pre-check's warning
    return [] if _has_agent(ServerHealth.objects.filter(server=server).first()) else [BACKUP_UNVERIFIED]


def server_warnings(client: Client) -> dict[str, list[str]]:
    """``warnings`` of each of ``client``'s servers in service, by server id (only those with one), for the deploy
    dialog. Read only."""
    # guard: unscoped-ok: the servers of a client the reader may see, for the deploy dialog's warnings
    servers = Server.objects.filter(client=client, archived_at__isnull=True, status__in=IN_SERVICE)
    ids = list(servers.values_list("pk", flat=True))
    # guard: unscoped-ok: the health rows of those servers whose agent has reported
    reporting = set(ServerHealth.objects.filter(server_id__in=ids, first_report_at__isnull=False)
                    .values_list("server_id", flat=True))  # fmt: skip
    return {str(pk): [BACKUP_UNVERIFIED] for pk in ids if pk not in reporting}


def _check_health_and_backup(server: Server) -> None:
    # guard: unscoped-ok: the server's health row, read for the pre-check
    health = ServerHealth.objects.filter(server=server).first()
    if health is not None and health.down:
        refuse("server_down")
    if not _has_agent(health):
        return  # no agent, so no backup can be seen: warned (``warnings``), not refused (deploy.sh backs up first)
    now = timezone.now()
    if now - health.first_report_at < BACKUP_FRESH:
        return  # the agent is new: deploy.sh's own pre-deploy backup covers the first 26 h (WORKFLOWS.md §2.2)
    # guard: unscoped-ok: the server's newest ok nightly backup, read for the pre-check
    nightly = BackupRun.objects.filter(
        server=server, kind=BackupRun.Kind.NIGHTLY, ok=True, stamp__gte=now - BACKUP_FRESH
    )
    if not nightly.exists():
        refuse("backup_stale")


# --- the first gated deploy (GAP 11b) ---------------------------------------------------------------------------------

# a deployment in one of these states ran deploy.sh for real (``started_at`` is set too: either one counts)
_RAN = (
    Deployment.State.RUNNING, Deployment.State.VERIFYING, Deployment.State.UNKNOWN, Deployment.State.NEEDS_HUMAN,
    Deployment.State.BLOCKED_BY_MIGRATION_GATE, Deployment.State.FAILED_AFTER_MIGRATE, Deployment.State.VERIFIED,
    Deployment.State.VERIFIED_ROLLED_BACK, Deployment.State.DEGRADED, Deployment.State.RECONCILED,
)  # fmt: skip


def _reports_no_release(server_id) -> bool:
    """The agent's last report has no ``release`` key at all. Not ``reported_version``: it drops a malformed version
    to "", which would read as "nothing runs". A report that is not the expected shape is not "no release" (fail
    closed)."""
    # guard: unscoped-ok: a system read of the server's last report, for the freshness check
    current = ServerHealth.objects.filter(server_id=server_id).values_list("current", flat=True).first()
    if current in (None, {}):
        return True
    if not isinstance(current, dict):
        return False
    detail = current.get("detail")
    if detail in (None, {}):
        return True
    return isinstance(detail, dict) and "release" not in detail


def fresh_server(server: Server) -> bool:
    """True only when every panel signal says ``server`` never ran a release (docs/design/first-gated-deploy.md §3
    (1-3)); any doubt is False. The server's own word (§3 (4)) is the dry-run's result line, checked by the engine."""
    if server.status != Server.Status.PROVISIONED or server.installed_release_id is not None:
        return False
    if not _reports_no_release(server.pk):
        return False
    # guard: unscoped-ok: whether the server was adopted with an app already on it (a system read)
    if ServerPrepare.objects.filter(server=server).exclude(adopted_version="").exists():
        return False
    # guard: unscoped-ok: whether any deployment of this server ever ran deploy.sh (a system read)
    ran = Deployment.objects.filter(server=server).filter(Q(started_at__isnull=False) | Q(state__in=_RAN))
    if ran.exists():
        return False
    # guard: unscoped-ok: whether any delivery to this server ever reached (or may have reached) the installer
    reached = FeatureDelivery.objects.filter(server=server).filter(
        Q(state__in=(FeatureDelivery.State.CONFIRMED, FeatureDelivery.State.UNKNOWN, FeatureDelivery.State.RUNNING))
        | Q(result__in=("installer_refused", "mismatch"))
    )
    return not reached.exists()


def shippable_file(client: Client) -> FeatureFile | None:
    """The file a first gated deploy may ship (§4 step 1): the client's newest ``FeatureFile``, ``signed`` or
    ``delivered``, not a rotation's paired file (nor a Mac rotation's, GAP 7), without ``suspended_mode``, signed by
    the active key, with 10 or more days left. None otherwise. Read only."""
    # guard: unscoped-ok: a system read of the client's newest file, for the first gated deploy's pre-check
    newest = FeatureFile.objects.filter(client_id=client.pk).order_by("-version").first()
    if newest is None or newest.state not in (FeatureFile.State.SIGNED, FeatureFile.State.DELIVERED):
        return None
    # guard: unscoped-ok: whether the file is a rotation's paired file (never shipped)
    if RotationFile.objects.filter(paired_file_id=newest.pk).exists():
        return None
    # guard: unscoped-ok: GAP 7: a Mac rotation's paired file goes only with its rotation (features rotate)
    if MacRotation.objects.filter(request_id=newest.request_id).exists():
        return None
    if "suspended_mode" in (newest.enabled or []):
        return None
    # guard: unscoped-ok: the active signing key's public fingerprint (a system read)
    active = SigningKey.objects.filter(state=SigningKey.State.ACTIVE).values_list("fingerprint", flat=True).first()
    if active is None or newest.signer_fingerprint not in (active,):
        return None
    if newest.expires_at - timezone.now() < timedelta(days=FEATURES_DAYS):
        return None
    return newest


def _check_first_gated(client: Client, server: Server, release: Release, kind: str, file: FeatureFile, *,
                       owner: bool) -> None:  # fmt: skip
    if not owner:
        raise Forbidden("Only an Owner may deploy a fresh server with its features file.", "owner_required")
    if not features.gating_keys(release.tag):  # the exception only narrows what a gated release needs
        refuse("first_gated_not_needed")
    if kind != Deployment.Kind.FIRST or not fresh_server(server):
        refuse("not_fresh")
    shippable = shippable_file(client)
    if shippable is None or file.client_id != client.pk or shippable.pk != file.pk:
        refuse("first_gated_file_not_shippable")


def first_gated_offer(client: Client, servers: list[Server], release: Release, *, owner: bool) -> dict:
    """What the deploy dialog may offer after ``features_file_not_confirmed`` (§4 step 1): an Owner, one fresh server
    of kind ``first``, and the client's shippable file. Ids, the version, a sha256 prefix, the modules and the expiry:
    never the file's bytes or its signature. Read only."""
    if not owner or len(servers) != 1 or not features.gating_keys(release.tag):
        return {"first_gated_available": False}
    (server,) = servers
    file = shippable_file(client)
    if known_version(server) or not fresh_server(server) or file is None:
        return {"first_gated_available": False}
    return {
        "first_gated_available": True,
        "first_gated": {
            "file": str(file.pk),
            "version": file.version,
            "sha256_prefix": file.sha256[:12],
            "modules": [key for key in file.enabled if isinstance(key, str)],
            "expires_at": file.expires_at.isoformat(),
            "server": str(server.pk),
            "server_label": server.label,
            "release": str(release.pk),
            "tag": release.tag,
        },
    }


def _adopted_unverified(server: Server) -> bool:
    """The server's newest finished prepare adopted it on a release that cannot verify a features file."""
    P = ServerPrepare.State
    # guard: unscoped-ok: a system read of the server's own prepares, for the pre-check
    done = ServerPrepare.objects.filter(server=server, state__in=(P.OK, P.KEY_LEFT, P.CLOSING))
    row = done.order_by("-created_at").first()
    return row is not None and row.floor_pending


def _check_mac_file(client: Client, server: Server, release: Release, kind: str, *, owner: bool) -> None:
    if not owner:
        raise Forbidden("Only an Owner may deploy on the Mac-signed features file.", "owner_required")
    if not features.gating_keys(release.tag) or features.confirmed_file_ok(client.pk, min_days=FEATURES_DAYS):
        refuse("mac_file_not_needed")
    if kind != Deployment.Kind.FIRST or not _adopted_unverified(server):
        refuse("not_adopted")


def mac_file_offer(servers: list[Server], *, owner: bool) -> dict:
    """What the deploy dialog may offer after ``features_file_not_confirmed``: the Owner's statement, for one server."""
    ok = owner and len(servers) == 1 and not known_version(servers[0]) and _adopted_unverified(servers[0])
    return {"mac_features_file_available": ok}


def _check_busy(client: Client, server: Server, *, job=None, deployment=None) -> None:
    # guard: unscoped-ok: system reads of the active job and deployments, for the serialization rule
    jobs = DeployJob.objects.filter(client=client, state=DeployJob.State.ACTIVE)
    if (jobs.exclude(pk=job.pk) if job is not None else jobs).exists():
        refuse("client_busy")
    # guard: unscoped-ok: the active deployments of the server, for the serialization rule
    active = Deployment.objects.filter(server=server, state__in=Deployment.ACTIVE)
    active = active.exclude(kind=Deployment.Kind.RECONCILE)
    if deployment is not None:
        active = active.exclude(pk=deployment.pk)
    if active.exists():
        refuse("server_busy")
    # guard: unscoped-ok: a features delivery running or queued on the server (PR 3h): one job per server
    deliveries = FeatureDelivery.objects.filter(server=server, state__in=FeatureDelivery.ACTIVE)
    if deployment is not None:  # GAP 11b: the one delivery a first gated deploy installs is its own
        deliveries = deliveries.exclude(deployment_id=deployment.pk)
    if deliveries.exists():
        refuse("server_busy")
    # guard: unscoped-ok: a prepare of the server under way (GAP 4; key_left too: root still accepts the panel key)
    if ServerPrepare.objects.filter(server=server, state__in=ServerPrepare.ACTIVE).exists():
        refuse("server_busy")
    if endpoints_busy(server):
        refuse("server_busy")


def endpoints_busy(server: Server) -> bool:
    """A panel-endpoints job (GAP 15) or a go-live demo purge of the server is queued or running (one job per server,
    both ways)."""
    # guard: unscoped-ok: a system read for the one-job-per-server rule
    jobs = EndpointsJob.objects.filter(server=server, state__in=EndpointsJob.ACTIVE)
    # guard: unscoped-ok: the same rule
    purges = DemoPurgeServer.objects.filter(server=server, state__in=DemoPurgeServer.ACTIVE)
    return jobs.exists() or purges.exists()


def check(
    permissions: dict, client: Client, server: Server, release: Release, *, job=None, deployment=None,
    first_gated: FeatureFile | None = None, mac_file: bool = False, owner: bool = False,
) -> str:  # fmt: skip
    """Every pre-check of an update or a first deploy, in the order of the table above; returns the kind
    (``first`` or ``update``). ``job`` and ``deployment`` are the caller's own rows, which do not count as busy.
    ``first_gated``: the file a first gated deploy ships (GAP 11b); ``mac_file``: an Owner says the Mac-signed file is
    on the adopted server; ``owner``: whether the person is an Owner."""
    _check_client(client)
    check_person(permissions, client)
    _check_release(client, release)
    _check_server(client, server)
    current = known_version(server)
    if not current:
        if server.status != Server.Status.PROVISIONED:
            refuse("version_unknown")
        kind = Deployment.Kind.FIRST
    else:
        if semver(release.tag) == semver(current) and not rebuild_due(client, server, release):
            refuse("same_version")
        if semver(release.tag) < semver(current):
            refuse("downgrade")
        kind = Deployment.Kind.UPDATE
        _check_health_and_backup(server)
    if first_gated is not None:
        _check_first_gated(client, server, release, kind, first_gated, owner=owner)
    elif mac_file:
        _check_mac_file(client, server, release, kind, owner=owner)
    elif features.gating_keys(release.tag) and not features.confirmed_file_ok(client.pk, min_days=FEATURES_DAYS):
        refuse("features_file_not_confirmed")
    _check_busy(client, server, job=job, deployment=deployment)
    return kind


# a run that delivered the release's images: deploy.sh's result, then the panel's verification
_DELIVERED_RESULTS = ("deployed", "updated_images")
_DELIVERED_STATES = (Deployment.State.VERIFIED, Deployment.State.DEGRADED)


def rebuild_due(client: Client, server: Server, release: Release) -> bool:
    """GAP 8b: the client has an accepted rebuild of ``release`` that the server has not been deployed since: no run
    of that release to the server that delivered images (``_DELIVERED_RESULTS``, then ``_DELIVERED_STATES``) started
    after the acceptance. The server is then expected to run the release's old images. Read only."""
    # guard: unscoped-ok: a system read of the client's accepted rebuilds of the release, for the version rule
    accepted = ReleaseRebuild.objects.filter(release=release, client=client, state=ReleaseRebuild.State.ACCEPTED)
    last = accepted.order_by("-accepted_at").values_list("accepted_at", flat=True).first()
    if last is None:
        return False
    # guard: unscoped-ok: a system read of the server's deployments of the release, for the version rule
    delivered = Deployment.objects.filter(
        server=server, release=release, result__in=_DELIVERED_RESULTS, state__in=_DELIVERED_STATES, started_at__gt=last
    )
    return not delivered.exists()


def same_version_deploy(row: Deployment) -> bool:
    """A deployment let through by ``rebuild_due``: an update to the version the server already ran when asked."""
    return row.kind == Deployment.Kind.UPDATE and bool(row.from_version) and row.from_version in (row.release.tag,)


def eligible_releases(client: Client, limit: int = 50) -> list[Release]:
    """The releases ``client`` may receive, for the deploy screen's picker (PR 3g): the client's own checks (decision
    23) and the release rows of the table above (available, mirrored and built for the client, not above the pin; no
    staging gate, decision 39), highest version first. Read only. The person's permission and the server rows (the
    version order, health, backup, busy) are checked when a deployment is requested."""
    try:
        _check_client(client)
    except CheckRefused:
        return []
    # guard: unscoped-ok: the candidate releases; each passes the release pre-checks below before it is listed
    candidates = Release.objects.filter(
        withdrawn=False, integrity_alert=False, prerelease=False, mirror_state=MirrorState.MIRRORED
    )
    eligible = []
    for release in sorted((r for r in candidates if semver(r.tag)), key=lambda r: semver(r.tag), reverse=True):
        try:
            _check_release(client, release)
        except CheckRefused:
            continue
        eligible.append(release)
        if len(eligible) >= limit:
            break
    return eligible


def _had_live_approval(original: Deployment) -> bool:
    """Whether the deployment a reconcile re-runs (through any chain of reconciles) was confirmed under a live rule."""
    row = original
    while row.kind == Deployment.Kind.RECONCILE and row.reconciles_id is not None:
        # guard: unscoped-ok: a system read of the deployment a reconcile re-runs, for its approval rule
        row = Deployment.objects.get(pk=row.reconciles_id)
    rules = Deployment.ApprovalRule
    return row.approval_rule in (rules.SECOND_PERSON, rules.SINGLE_HOLDER, rules.OWNER_BYPASS)


def check_reconcile(
    permissions: dict, client: Client, server: Server, release: Release, *, original: Deployment
) -> None:
    """A reconcile re-run (WORKFLOWS.md §2.4) of the original's target: the person, the client, the server and the
    channel are checked again, and so is the release (``_check_release``): a re-run pulls and switches to it again, so
    one withdrawn or under an integrity alert since, no longer mirrored for the client, or now above the client's pin is
    refused like a new request (finish such a deployment by hand, BREAK_GLASS.md §3, or deploy another release). Not
    checked, on purpose: the version order (``same_version``, ``downgrade``: what runs there is the unclear part, and a
    re-run of the same target is what a reconcile is), the probe and the backup (a half-finished deploy may be why the
    server is down; deploy.sh takes its own backup before it migrates) and the features file (checked for the original;
    deploy.sh checks the file itself).

    A reconcile needs no new approval, so for a ``live`` client the deployment it re-runs must have had a live one: one
    that started while the client was UAT (``not_required``) is refused (``reconcile_needs_live_deploy``)."""
    _check_client(client)
    check_person(permissions, client)
    if client.stage == Client.Stage.LIVE and not _had_live_approval(original):
        refuse("reconcile_needs_live_deploy")
    _check_release(client, release)
    _check_server(client, server)
