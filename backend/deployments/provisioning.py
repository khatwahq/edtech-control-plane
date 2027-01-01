"""GAP 4: "prepare a new server" from the panel (docs/design/prepare-server.md). Owner only, step-up
``deploy.provision``, the server's label typed, audited, one server per request.

**The flow.** ``request`` (an Owner, the label typed, a verified release with ``server_scripts``, both of the server's
keys present, step-up ``deploy.provision``) creates a ``ServerPrepare`` (``requested``) and queues the ssh-worker's
host-key scan (``remote.prepare_jobs.scan``: no login, nothing runs). ``record_scan`` moves it to ``host_key_shown``
(no pin yet), straight to ``confirmed`` (the pin exists and the server presents it) or ``failed``
(``host_key_mismatch``, with the critical host-key alert). ``confirm_host_key`` (an Owner, the presented fingerprint
echoed) pins it through ``fleet.set_host_key`` (step-up ``servers.set_host_key``, every Owner told, the 1-hour hold).
``run`` (an Owner, the label typed, step-up ``deploy.provision``, the hold over) queues the default worker's ``fetch``
(the release's scripts from its commit, each checked against the signed sha256), which queues the ssh-worker's run
(``remote.prepare_jobs.run``). That job runs two root sessions, each with the scripts on stdin: first the platform's
``server-baseline.sh --swap 4`` (GAP 4b, ``baseline``; :func:`record_baseline` decides on its result line's ``status``
and ``exit_code`` only, :func:`parse_baseline`), and only when it ended ``ok``, ``edtech-ops-setup.sh`` (``running``),
and then the steps of ``STAGES`` the release brings files for (``app``: ``server-app.sh``, ``env``: ``server-env.sh``,
``sites``: ``server-sites.sh``, ``harden``: ``server-harden.sh``; :func:`record_stage`). ``record_run`` decides on the
setup's result line the same way (:func:`parse_result`; GAP 4c: it also keeps the report-signing key's fingerprint the
line names, which the prepare pins for the monthly ingest when it ends ``ok``, :func:`_pin_report_key`); on ``ok`` the
server becomes ``provisioned``; after the last step the same job removes the panel's root key line (``record_close``):
``ok``, or ``key_left`` when root still accepts the key (a critical alert; ``remove_key`` tries again). Any failure
ends ``failed`` with a fixed ``failure_code`` and its scrubbed log; "Run again" is a new request (the setup is
idempotent).

**The ssh-worker's side** (``claim_*``/``record_*``): it has no ``DATA_KEK``, so its outcomes are ``fleet.SshEvent``
rows (``server.prepare_finished``, ``server.prepare_key_left``) that the default worker records with their alerts and
Owner notices. ``tick`` (the default worker, every minute) fails a step still in progress past its deadline.

Lock order (web): the actor, the server, the prepare row, the session, the step-up, the audit event.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from accounts import services as accounts
from audit import services as audit
from core.security import constant_time_equals
from envbackup import services as envbackup
from features.models import SigningKey
from finance import services as finance
from fleet import services as fleet
from fleet.models import DELIVERY_STATUSES, Server, ServerCredential
from rbac import services as rbac
from releases import services as releases
from releases.models import Release

from . import prechecks, server_logins
from .exceptions import Conflict, Forbidden, Invalid
from .models import Deployment, ServerPrepare, ServerPrepareFile, ServerPrepareStage

logger = logging.getLogger(__name__)

PURPOSE = "deploy.provision"
P = ServerPrepare.State
STATES = (Server.Status.PLANNED, Server.Status.PROVISIONED)  # a server that may be prepared (again)
SCAN_LIMIT = timedelta(minutes=5)
CONFIRM_LIMIT = timedelta(hours=24)  # the provisioning key lives 24 h from its issue anyway
FETCH_LIMIT = timedelta(minutes=10)
BASELINE_LIMIT = timedelta(minutes=25)  # the transport's 20 minutes (apt on a fresh VPS), and a margin
RUN_LIMIT = timedelta(minutes=20)  # the transport's 15 minutes, and a margin
APP_LIMIT = timedelta(minutes=8)  # the transport's 5 minutes, and a margin
ENV_LIMIT = timedelta(minutes=13)  # the transport's 10 minutes, and a margin
SITES_LIMIT = timedelta(minutes=13)  # the same
HARDEN_LIMIT = timedelta(minutes=8)
CLOSE_LIMIT = timedelta(minutes=10)
# The ssh-worker runs one task at a time, so a prepare's SSH step may wait behind a deploy (15 minutes each, several in
# a row). Until the ssh-worker claims it, a step's deadline is this wait; the step's own limit (SCAN_LIMIT, RUN_LIMIT,
# CLOSE_LIMIT) starts at the claim, so the tick never times out a step while it runs on the server.
QUEUE_LIMIT = timedelta(hours=1)
SSH_SCAN, SSH_RUN, SSH_CLOSE = "remote.prepare_jobs.scan", "remote.prepare_jobs.run", "remote.prepare_jobs.close"
FETCH_TASK = "deployments.tasks.prepare_fetch"
LOG_LINES, LOG_LINE = 400, 500
SLUG_MIN, SLUG_MAX = 3, 40  # the platform's server-app.sh, server-env.sh and dispatcher accept no other length
APEX_ONLY = ("www.", "api.", "dashboard.")  # server-env.sh adds these to the domain itself
# server-sites.sh's own rule (and remote.actions.EMAIL, which a test compares)
CONTACT_EMAIL = re.compile(r"(?=.{1,254}\Z)[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
FROM_SETTING = "REMOTE_PREPARE_FROM"

# Every ``failure_code`` a prepare can end with (the frontend has a sentence for each: a test reads this tuple).
FAILURE_CODES = (
    # the job itself
    "cancelled", "timeout", "lost", "no_result_line", "setup_failed", "host_key_mismatch", "host_key_changed",
    "client_changed",
    "requester_not_owner", "server_state", "worker_error",
    # the baseline before the setup (GAP 4b): its result line decides, as the setup's does
    "baseline_missing", "baseline_failed", "baseline_no_result", "baseline_lost",
    # the steps after the setup (``STAGES``): the same three ways to fail
    "app_failed", "app_no_result", "app_lost", "env_failed", "env_no_result", "env_lost",
    # the sites step tells two failures apart by its exit code: DNS not ready (nothing changed), and "try later"
    "sites_failed", "sites_no_result", "sites_lost", "sites_dns_not_ready", "sites_certificate_later",
    # the last step: the login of the panel did not answer, or the script would lock everybody out (nothing changed)
    "harden_failed", "harden_no_result", "harden_lost", "harden_lockout", "ops_login_failed",
    # the release and its scripts (releases.server_scripts, the GitHub fetch)
    "release_not_deployable", "invalid_version", "release_not_verified", "no_server_scripts", "bad_server_scripts",
    "bad_server_files",
    "server_scripts_incomplete", "git_sha_mismatch", "script_not_listed", "script_too_large", "script_sha256_mismatch",
    "script_set_mismatch", "fetch_network", "fetch_rate_limited", "fetch_unauthorized", "fetch_bad_response",
    "fetch_not_configured",
    # refused by the ssh-worker before or at the connection (remote.services)
    "not_ssh_worker", "server_not_found", "server_archived", "address_not_public", "host_hold", "no_key",
    "bootstrap_key_expired", "key_unreadable", "host_key_unknown", "auth_refused", "unreachable", "bad_key",
    "not_configured", "invalid_slug", "invalid_from", "invalid_command", "invalid_scripts", "invalid_key",
    "invalid_domain", "invalid_registry_host", "invalid_hooks_base_url", "invalid_features_key",
    "invalid_recipient", "invalid_contact_email", "invalid_address", "invalid_access_keys",
)  # fmt: skip


# --- helpers ---------------------------------------------------------------------------------------------------------


def _session(request):
    return getattr(request, "staff_session", None)


def _details(row: ServerPrepare, **extra) -> dict:
    return {"prepare_id": str(row.pk), "tag": row.release.tag, **extra}


def _send(name: str, prepare_id) -> None:
    """Sends a task by name (deployments never imports remote). The id only."""
    from celery import current_app

    try:
        current_app.send_task(name, args=[str(prepare_id)])
    except Exception:  # the broker is down: the tick fails the step at its deadline; nothing ran
        logger.warning("could not queue %s for prepare %s", name, prepare_id)


def configured_from() -> str:
    """``--from`` for the edtech-ops key (the panel's own address or network): ``REMOTE_PREPARE_FROM``, checked by the
    ssh-worker (``remote.actions.check_from``). Empty: every prepare is refused ``not_configured``."""
    return str(getattr(settings, FROM_SETTING, "") or "").strip()


def _owner(actor) -> None:
    if not rbac.is_owner(actor):
        raise Forbidden("Only an Owner may prepare a server.", "owner_required")


def _label(server: Server, typed: str) -> None:
    if (typed or "").strip() not in (server.label,):
        raise Invalid("Type the server's name exactly to confirm.", "confirmation_mismatch")


def _lock_server(pk) -> Server:
    # guard: unscoped-ok: the server the view found (an Owner reads every server), locked
    server = Server.objects.select_for_update(no_key=True, of=("self",)).select_related("client").filter(pk=pk).first()
    if server is None:
        raise Conflict("The server no longer exists.", "not_found")
    return server


def _lock(pk) -> ServerPrepare | None:
    rows = ServerPrepare.objects.select_related("release", "server")  # guard: unscoped-ok: the view's (Owner) or task's
    return rows.select_for_update(no_key=True, of=("self",)).filter(pk=pk).first()


def _raise_first(problems: Iterator[Conflict]) -> None:
    problem = next(problems, None)
    if problem is not None:
        raise problem


# Each rule is written once, as a generator of what is wrong: ``request`` and the steps raise the first, ``blockers``
# (the dry run) lists them all, so the two cannot drift.


def _server_problems(server: Server) -> Iterator[Conflict]:
    if server.archived_at is not None or server.status == Server.Status.DECOMMISSIONED:
        yield Conflict("An archived or decommissioned server cannot be prepared.", "server_archived")
        return
    if server.status not in STATES:
        yield Conflict("Only a planned or provisioned server can be prepared.", "server_state")
    if server.client is None:
        yield Conflict("Assign the server to its client first: the app folder is named after the client.", "no_client")
    elif not SLUG_MIN <= len(server.client.slug) <= SLUG_MAX:
        yield Conflict("The client's short name must have 3 to 40 characters: it names the app folder.", "slug_length")
    if not server.address:
        yield Conflict("Record the server's address first.", "no_address")


def _env_problems(server: Server) -> Iterator[Conflict]:
    """What the env files need (``server-env.sh``), known before anything runs."""
    domain = server.client.domain if server.client is not None else ""
    if server.client is not None and not domain:
        yield Conflict("Record the client's domain first: the app's addresses are made from it.", "no_domain")
    elif domain.startswith(APEX_ONLY):
        yield Conflict("The client's domain must be the main one, without www., api. or dashboard.", "domain_not_apex")
    if fleet.endpoint_rules.problem():
        yield Conflict("The panel's own registry host and hooks address are not set.", "endpoints_not_configured")
    # guard: unscoped-ok: whether the panel has an active signing key
    if not SigningKey.objects.filter(state=SigningKey.State.ACTIVE).exists():
        yield Conflict("The panel has no signing key: the app could not check its features file.", "no_features_key")


def _people_problems(server: Server) -> Iterator[Conflict]:
    """Owner decisions O4 and O5: somebody can log in to the server, and its secrets can be recovered."""
    if not server_logins.lines_for(server.pk):
        yield Conflict(
            "No person's SSH key would get on this server. Add one first.",
            "no_access_key",
        )
    if not envbackup.configured_tag():
        yield Conflict("Set the company recovery key first: the server's secrets are sealed to it.", "no_recovery_key")


def _second_server(server: Server) -> Iterator[Conflict]:
    """The panel records one domain for each client, so a second server would be given the first one's addresses."""
    # guard: unscoped-ok: whether the client of the server being prepared has another one already set up
    others = Server.objects.filter(
        client_id=server.client_id, archived_at__isnull=True, status__in=DELIVERY_STATUSES
    ).exclude(pk=server.pk)
    if server.client_id is not None and others.exists():
        yield Conflict(
            "This client has one domain, and another of its servers uses it. A test server needs a domain of its own.",
            "second_server",
        )


def _sites_problems(server: Server) -> Iterator[Conflict]:
    """What the sites and the certificate need (``server-sites.sh``). The domain is asked for by the env files."""
    if server.address and ":" in server.address:
        yield Conflict("The sites step needs the server's IPv4 address.", "address_not_ipv4")
    if not CONTACT_EMAIL.fullmatch(str(getattr(settings, "ACME_CONTACT_EMAIL", "") or "").strip()):
        yield Conflict("The contact address for certificates (ACME_CONTACT_EMAIL) is not set.", "no_contact_email")


def _step_problems(server: Server) -> Iterator[Conflict]:
    yield from _people_problems(server)
    yield from _second_server(server)
    yield from _env_problems(server)
    yield from _sites_problems(server)


def _address_problems() -> Iterator[Conflict]:
    if not configured_from():
        yield Conflict("The panel's address for the server key (REMOTE_PREPARE_FROM) is not set.", "not_configured")


def _key_problems(server: Server) -> Iterator[Conflict]:
    key = fleet.active_ssh_key(server.pk, ServerCredential.Kind.SSH_BOOTSTRAP)
    if key is None:
        yield Conflict("The server has no provisioning key: make its keys first.", "no_provisioning_key")
    elif key.expires_at is None or key.expires_at <= timezone.now():
        yield Conflict("The provisioning key has expired: make a new one.", "provisioning_key_expired")
    if fleet.active_ssh_key(server.pk, ServerCredential.Kind.SSH_EDTECH_OPS) is None:
        yield Conflict("The server has no edtech-ops key: make its keys first.", "no_edtech_ops_key")


def _check_server(server: Server) -> None:
    _raise_first(_server_problems(server))


def _check_keys(server: Server) -> None:
    _raise_first(_key_problems(server))


RELEASE_REFUSALS = {
    "no_server_scripts": "This release lists no server scripts; prepare needs v1.3.0 or later.",
    "baseline_missing": "This release has no server-baseline.sh; prepare needs v1.3.0 or later.",
}


def _check_release(release: Release) -> None:
    try:
        releases.listed_server_files(release)  # its scripts first
    except releases.ScriptsRefused as exc:
        raise Conflict(RELEASE_REFUSALS.get(exc.code, "This release cannot prepare a server."), exc.code) from None


def _check_env(server: Server, release: Release) -> None:
    if releases.listed_server_files(release) is not None:  # an older release brings no step after the setup
        _raise_first(_step_problems(server))


def _busy_problems(server: Server, *, exclude=None) -> Iterator[Conflict]:
    # guard: unscoped-ok: whether the server has another active prepare or a deployment under way
    others = ServerPrepare.objects.filter(server=server, state__in=ServerPrepare.ACTIVE)
    if exclude is not None:
        others = others.exclude(pk=exclude)
    if others.exists():
        yield Conflict("This server is already being prepared.", "prepare_in_progress")
    # guard: unscoped-ok: whether a deployment of the server is under way
    if Deployment.objects.filter(server=server, state__in=Deployment.ACTIVE).exists():
        yield Conflict("A deployment of this server is under way.", "server_busy")
    if prechecks.endpoints_busy(server):  # GAP 15
        yield Conflict("A panel-endpoints job of this server is under way.", "server_busy")


def _busy(server: Server, *, exclude=None) -> None:
    _raise_first(_busy_problems(server, exclude=exclude))


def _verified_releases() -> list[Release]:
    # guard: unscoped-ok: an Owner's list of releases for the prepare dialog (releases are not client data)
    rows = Release.objects.filter(withdrawn=False, integrity_alert=False, release_signature="verified")
    return list(rows.order_by("-published_at", "-tag")[:50])


def usable_releases() -> list[Release]:
    """The releases a server may be prepared from, newest first: verified, with ``server_scripts`` and the baseline."""
    return [release for release in _verified_releases() if releases.usable_for_prepare(release)]


def has_usable_release() -> bool:
    return any(releases.usable_for_prepare(release) for release in _verified_releases())


def blockers(server: Server, *, release_ready: bool | None = None) -> list[str]:
    """The dry run: the codes a request to prepare ``server`` would be refused with, in the request's order. Reads only,
    without locks, so ``request`` still decides. The release is not chosen yet: ``no_usable_release`` when none would
    do (``release_ready``: that answer, for a caller that asks about several servers). Who asks, the typed name and the
    step-up are not part of it."""
    codes = [problem.code for problem in _server_problems(server)]
    codes += [problem.code for problem in _address_problems()]
    usable = [] if release_ready is False else usable_releases()
    if not usable:
        codes.append("no_usable_release")
    # The steps after the setup: those of the newest release, which the dialog offers first. With no release yet, the
    # next one brings them, so what they need is already listed and can be prepared early.
    if not usable or releases.listed_server_files(usable[0]) is not None:
        codes += [problem.code for problem in _step_problems(server)]
    codes += [problem.code for problem in (*_key_problems(server), *_busy_problems(server))]
    return list(dict.fromkeys(codes))


def refused_releases(limit: int = 5) -> list[tuple[Release, str]]:
    """The newest verified releases that cannot prepare a server, each with its fixed code (``baseline_missing`` for
    one built before the platform's baseline): the dialog says why they are not offered."""
    out = []
    for release in _verified_releases():
        try:
            releases.listed_server_files(release)
        except releases.ScriptsRefused as exc:
            out.append((release, exc.code))
            if len(out) >= limit:
                break
    return out


# --- the Owner's steps (web) -----------------------------------------------------------------------------------------


@audit.refusals("server.prepare_requested", target_type="server", target_arg="server")
def request(actor, server: Server, *, release_id, confirm_label: str, request=None) -> ServerPrepare:
    """A new prepare of ``server``: the scan of its host key is queued. One active prepare per server."""
    with transaction.atomic():
        actor, _permissions = rbac.lock_actor(actor)
        _owner(actor)
        server = _lock_server(server.pk)
        _label(server, confirm_label)
        _check_server(server)
        _raise_first(_address_problems())
        # guard: unscoped-ok: the release named in the request; listed() decides whether it may be used
        release = Release.objects.filter(pk=release_id).first()
        if release is None:
            raise Invalid("No such release.", "unknown_release")
        _check_release(release)
        _check_env(server, release)
        _check_keys(server)
        _busy(server)
        rbac.require_session(actor, request)
        accounts.require_step_up(_session(request), PURPOSE)
        try:
            with transaction.atomic():
                row = ServerPrepare.objects.create(  # guard: unscoped-ok: system write under the server's lock
                    server=server,
                    client=server.client,
                    release=release,
                    requested_by=actor,
                    deadline=timezone.now() + QUEUE_LIMIT,  # SCAN_LIMIT from the claim
                )
        except IntegrityError:
            raise Conflict("This server is already being prepared.", "prepare_in_progress") from None
        audit.record(
            "server.prepare_requested", actor=actor, target_type="server", target_id=server.pk, request=request,
            details=_details(row),
        )  # fmt: skip
        transaction.on_commit(lambda: _send(SSH_SCAN, row.pk))
    return row


def _row_of(server: Server, prepare: ServerPrepare, states) -> ServerPrepare:
    row = _lock(prepare.pk)
    if row is None or row.server_id != server.pk or row.state not in states:
        raise Conflict("This prepare is not at that step.", "wrong_state")
    return row


def _check_client(server: Server, row: ServerPrepare) -> None:
    """A prepare belongs to the client it was asked for: every step works in that client's folder, with its name and
    domain, and the open page names that client."""
    if server.client_id != row.client_id:
        raise Conflict("The server moved to another client: start a new prepare.", "client_changed")


@audit.refusals("server.prepare_host_key_confirmed", target_type="server", target_arg="server")
def confirm_host_key(actor, server: Server, prepare: ServerPrepare, *, fingerprint: str, request=None) -> ServerPrepare:
    """The Owner confirms the presented host key (compared with the provider's console): it is pinned through
    ``fleet.set_host_key`` (step-up ``servers.set_host_key``, every Owner told; the 1-hour hold only when the server
    was prepared before)."""
    with transaction.atomic():
        actor, _permissions = rbac.lock_actor(actor)
        _owner(actor)
        server = _lock_server(server.pk)
        row = _row_of(server, prepare, (P.HOST_KEY_SHOWN,))
        _check_client(server, row)
        _check_server(server)
        if not row.presented_fingerprint or (fingerprint or "").strip() != row.presented_fingerprint:
            raise Invalid("The fingerprint does not match the one the server presented.", "fingerprint_mismatch")
        if server.ssh_host_key_fingerprint:  # pinned meanwhile by another path: start again
            raise Conflict("The server's host key was pinned meanwhile: start the prepare again.", "host_key_changed")
        row.state, row.confirmed_fingerprint = P.CONFIRMED, row.presented_fingerprint
        row.confirmed_by, row.confirmed_at = actor, timezone.now()
        row.deadline = timezone.now() + CONFIRM_LIMIT
        row.version += 1
        row.save()
        fleet.set_host_key(
            actor, server, changes={"ssh_host_key_fingerprint": row.confirmed_fingerprint}, version=server.version,
            request=request,
        )  # fmt: skip
        audit.record(
            "server.prepare_host_key_confirmed", actor=actor, target_type="server", target_id=server.pk,
            request=request, details=_details(row, fingerprint=row.confirmed_fingerprint),
        )  # fmt: skip
    return row


@audit.refusals("server.prepare_started", target_type="server", target_arg="server")
def run(actor, server: Server, prepare: ServerPrepare, *, confirm_label: str, request=None) -> ServerPrepare:
    """The Owner runs the setup (the label typed, step-up ``deploy.provision``): the default worker fetches and checks
    the scripts, then the ssh-worker runs them. Refused while the pin's hold runs."""
    with transaction.atomic():
        actor, _permissions = rbac.lock_actor(actor)
        _owner(actor)
        server = _lock_server(server.pk)
        row = _row_of(server, prepare, (P.CONFIRMED,))
        _check_client(server, row)
        _label(server, confirm_label)
        _check_server(server)
        if server.ssh_host_key_fingerprint != row.confirmed_fingerprint or not row.confirmed_fingerprint:
            raise Conflict("The server's host key changed after it was confirmed.", "host_key_changed")
        if fleet.host_hold_active(server):
            raise Conflict("The 1-hour hold after pinning the host key is still running.", "host_hold")
        _check_release(row.release)
        _check_env(server, row.release)
        _check_keys(server)
        _busy(server, exclude=row.pk)
        rbac.require_session(actor, request)
        accounts.require_step_up(_session(request), PURPOSE)
        now = timezone.now()
        row.state, row.started_by, row.started_at = P.FETCHING, actor, now
        row.deadline, row.claimed_at = now + FETCH_LIMIT, None
        row.version += 1
        row.save()
        audit.record(
            "server.prepare_started", actor=actor, target_type="server", target_id=server.pk, request=request,
            details=_details(row),
        )  # fmt: skip
        transaction.on_commit(lambda: _send(FETCH_TASK, row.pk))
    return row


@audit.refusals("server.prepare_key_removal_requested", target_type="server", target_arg="server")
def remove_key(actor, server: Server, prepare: ServerPrepare, *, confirm_label: str, request=None) -> ServerPrepare:
    """``key_left``: the Owner asks the panel to remove its root key line again (the label typed, step-up). An
    ``auth_refused`` then counts as removed (the Owner may have removed it by hand)."""
    with transaction.atomic():
        actor, _permissions = rbac.lock_actor(actor)
        _owner(actor)
        server = _lock_server(server.pk)
        row = _row_of(server, prepare, (P.KEY_LEFT,))
        _label(server, confirm_label)
        rbac.require_session(actor, request)
        accounts.require_step_up(_session(request), PURPOSE)
        row.state, row.deadline, row.claimed_at = P.CLOSING, timezone.now() + QUEUE_LIMIT, None
        row.version += 1
        row.save()
        audit.record(
            "server.prepare_key_removal_requested", actor=actor, target_type="server", target_id=server.pk,
            request=request, details=_details(row),
        )  # fmt: skip
        transaction.on_commit(lambda: _send(SSH_CLOSE, row.pk))
    return row


@audit.refusals("server.prepare_cancelled", target_type="server", target_arg="server")
def cancel(actor, server: Server, prepare: ServerPrepare, *, request=None) -> ServerPrepare:
    """Before the setup runs: ``requested``, ``host_key_shown`` or ``confirmed`` end ``failed`` / ``cancelled``."""
    with transaction.atomic():
        actor, _permissions = rbac.lock_actor(actor)
        _owner(actor)
        server = _lock_server(server.pk)
        row = _row_of(server, prepare, (P.REQUESTED, P.HOST_KEY_SHOWN, P.CONFIRMED))
        rbac.require_session(actor, request)
        _end(row, "cancelled")
        audit.record(
            "server.prepare_cancelled", actor=actor, target_type="server", target_id=server.pk, request=request,
            details=_details(row),
        )  # fmt: skip
    return row


# --- the workers' side -----------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Claim:
    prepare_id: object
    server_id: object
    release_id: object


def _end(row: ServerPrepare, code: str) -> None:
    row.state, row.failure_code = P.FAILED, code[:48]
    row.finished_at, row.deadline, row.claimed_at = timezone.now(), None, None
    row.version += 1
    row.save()


def _stage_details(row: ServerPrepare) -> dict:
    found = {}
    # guard: unscoped-ok: the steps of the prepare this transaction holds locked
    for stage in ServerPrepareStage.objects.filter(prepare=row):
        summary = stage.summary
        found.update({f"{stage.name}_{key}": summary.get(field) for key, field in STAGE_AUDIT if field in summary})
    return found


def _finished_event(row: ServerPrepare, **extra) -> None:
    """``server.prepare_finished`` through the ssh-worker's outbox: the default worker records it, opens or resolves
    the alert (``fleet._prepare_alert``, by ``state``) and tells every Owner."""
    label = row.server.label
    if row.state == P.FAILED:
        alert = f"Preparing server {label} failed ({row.failure_code}). Open the server's Prepare dialog for the log."
        subject = f"Server {label}: prepare failed"
    else:
        alert, subject = "", f"Server {label}: prepared"
    fleet.ssh_event(
        "server.prepare_finished",
        actor=audit.SYSTEM,
        server_id=row.server_id,
        details=_details(
            row,
            state=row.state,
            failure=row.failure_code,
            result_status=row.result_status,
            result_exit=row.result_exit_code,
            changed=row.result_changed,
            floor=row.result_floor,
            release_pin=row.result_release_pin,
            root_line_removed=row.root_line_removed,
            baseline_status=row.baseline.get("status", ""),
            baseline_exit=row.baseline.get("exit_code"),
            baseline_changed=row.baseline.get("changed"),
            **_stage_details(row),
            report_signer=row.result_report_fingerprint_code,
            report_signer_fingerprint=row.result_report_fingerprint,
            **extra,
        ),
        alert_text=alert,
        owners=(subject, f"{subject}. Release {row.release.tag}. The audit log has the details."),
    )


def _pin_report_key(row: ServerPrepare) -> None:
    """GAP 4c: a prepare that ended ``ok`` pins the report key its setup named, read over the pinned root session, so
    the monthly ingest trusts that key on first sight (``finance.services.pin_report_key_from_prepare``). In the
    caller's transaction."""
    if row.state == P.OK and row.result_report_fingerprint:
        finance.pin_report_key_from_prepare(row.server_id, row.pk, row.result_report_fingerprint)


def _fail(prepare_id, code: str) -> None:
    with transaction.atomic():
        row = _lock(prepare_id)
        if row is None or row.state not in ServerPrepare.ACTIVE or row.state == P.KEY_LEFT:
            return
        _end(row, code)
        _finished_event(row)


def claim_scan(prepare_id) -> Claim | None:
    with transaction.atomic():
        row = _lock(prepare_id)
        if row is None or row.state != P.REQUESTED or row.claimed_at is not None:
            return None
        row.claimed_at = timezone.now()
        row.deadline = row.claimed_at + SCAN_LIMIT  # the step's own limit starts now (QUEUE_LIMIT)
        row.save(update_fields=["claimed_at", "deadline", "updated_at"])
        return Claim(row.pk, row.server_id, row.release_id)


def record_scan(prepare_id, presented: str | None, *, refusal: str = "") -> None:
    """The fingerprint the server presented: no pin yet → ``host_key_shown``; the pin presented → ``confirmed``; any
    other key → ``failed`` ``host_key_mismatch`` (the critical host-key alert, as for every SSH job)."""
    with transaction.atomic():
        row = _lock(prepare_id)
        if row is None or row.state != P.REQUESTED:
            return
        if refusal or not presented:
            _end(row, refusal or "unreachable")
            _finished_event(row)
            return
        # guard: unscoped-ok: the server of the prepare this transaction holds locked
        pinned = Server.objects.filter(pk=row.server_id).values_list("ssh_host_key_fingerprint", flat=True).first()
        row.presented_fingerprint, row.claimed_at = presented[:50], None
        if not pinned:
            row.state, row.deadline = P.HOST_KEY_SHOWN, timezone.now() + CONFIRM_LIMIT
            row.version += 1
            row.save()
            return
        if presented == pinned:
            row.state, row.confirmed_fingerprint = P.CONFIRMED, pinned
            row.deadline = timezone.now() + CONFIRM_LIMIT
            row.version += 1
            row.save()
            return
        _end(row, "host_key_mismatch")
        fleet.ssh_event(
            "server.host_key_mismatch", actor=audit.SYSTEM, server_id=row.server_id,
            details={"expected_fingerprint": pinned, "presented_fingerprint": presented[:50], "reason": "changed",
                     "command": "prepare_scan"},
            alert_text=(
                f"Server {row.server.label}: its SSH host key is not the pinned one (pinned {pinned}, presented "
                f"{presented[:50]}). The panel stopped preparing it. Check the server before anything."
            ),
        )  # fmt: skip
        _finished_event(row)


def fetch(prepare_id) -> None:
    """The default worker: the release's server scripts from its commit, each checked against the signed sha256, stored
    on the prepare; then the ssh-worker's run is queued. Any refusal ends the prepare ``failed`` before any SSH."""
    # guard: unscoped-ok: the prepare the task names (a system read)
    row = ServerPrepare.objects.select_related("release").filter(pk=prepare_id, state=P.FETCHING).first()
    if row is None:
        return
    try:
        listing = releases.listed_server_scripts(row.release)
        files = {}
        for name in listing.files:
            files[name] = releases.fetch_server_script(listing, name)
        releases.check_server_scripts(listing, files)
        digests = dict(listing.files)
        pinned = releases.listed_server_files(row.release)
        if pinned is not None:  # what the app step installs (a release before v1.3.1 has none)
            app, paths = pinned
            for role, path in paths.items():
                name = ServerPrepareFile.FILES + role
                files[name], digests[name] = releases.fetch_server_file(app, role, path), app.files[role]
    except releases.ScriptsRefused as exc:
        _fail(prepare_id, exc.code)
        return
    except releases.FetchError as exc:
        _fail(prepare_id, f"fetch_{exc.code}")
        return
    with transaction.atomic():
        row = _lock(prepare_id)
        if row is None or row.state != P.FETCHING:
            return
        # guard: unscoped-ok: the files of the prepare this transaction holds locked
        if ServerPrepareFile.objects.filter(prepare=row).exists():
            return  # a repeated task: the first one stored them
        for name, content in sorted(files.items()):
            ServerPrepareFile.objects.create(  # guard: unscoped-ok: system write under the prepare's lock
                prepare=row, name=name, sha256=digests[name], content=content
            )
        row.state, row.deadline, row.claimed_at = P.BASELINE, timezone.now() + QUEUE_LIMIT, None
        row.version += 1
        row.save()
        transaction.on_commit(lambda: _send(SSH_RUN, row.pk))


def _claim_root_step(prepare_id, state, limit) -> Claim | None:
    """The ssh-worker takes a root step (the baseline, then the setup) once: the state, the requester still an Owner,
    the server still preparable and still the client's (else ``client_changed``), and the pin still the one the
    Owner confirmed (else ``host_key_changed``)."""
    with transaction.atomic():
        row = _lock(prepare_id)
        if row is None or row.state != state or row.claimed_at is not None:
            return None
        server = _lock_server(row.server_id)
        code = ""
        if row.started_by is None or not rbac.is_owner(row.started_by):
            code = "requester_not_owner"
        elif server.archived_at is not None or server.status not in STATES:
            code = "server_state"
        elif server.client_id != row.client_id:
            code = "client_changed"
        elif not row.confirmed_fingerprint or server.ssh_host_key_fingerprint != row.confirmed_fingerprint:
            code = "host_key_changed"
        if code:
            _end(row, code)
            _finished_event(row)
            return None
        row.claimed_at = timezone.now()
        row.deadline = row.claimed_at + limit  # the step's own limit starts now (QUEUE_LIMIT)
        row.save(update_fields=["claimed_at", "deadline", "updated_at"])
        return Claim(row.pk, row.server_id, row.release_id)


def claim_baseline(prepare_id) -> Claim | None:
    return _claim_root_step(prepare_id, P.BASELINE, BASELINE_LIMIT)


def claim_run(prepare_id) -> Claim | None:
    return _claim_root_step(prepare_id, P.RUNNING, RUN_LIMIT)


def claim_stage(prepare_id, name: str) -> Claim | None:
    """The ssh-worker takes one step after the setup, with the setup's own checks; its row starts here."""
    with transaction.atomic():
        claim = _claim_root_step(prepare_id, STAGES[name].state, STAGES[name].limit)
        if claim is not None:
            ServerPrepareStage.objects.create(  # guard: unscoped-ok: system write under the prepare's lock
                prepare_id=claim.prepare_id, name=name, started_at=timezone.now()
            )
        return claim


# --- the result line and the log -------------------------------------------------------------------------------------

_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_B64_RUN = re.compile(r"[A-Za-z0-9+/=]{40,}")
_HEX = re.compile(r"[0-9a-f]+")
_ASSIGNED = re.compile(r"(?i)\b([A-Z0-9_]*(?:PASS|SECRET|TOKEN|KEY)[A-Z0-9_]*)=\S+")
_SECRETISH = r"[a-z0-9_-]*(?:pass|secret|token|key|credential|auth)[a-z0-9_-]*"
# "password": "…" / 'token': '…' (JSON or a Python dict); "release_key" is the setup's public result field
_QUOTED = re.compile(r"""(?i)(["'])(?!release_key\1)(""" + _SECRETISH + r""")\1(\s*:\s*)(["'])(?:\\.|(?!\4).)*\4""")
# --password value / --token=value; a path value (--pubkey /root/…/edtech-ops.pub) names a file: not a secret
_FLAG = re.compile(r"(?i)(--" + _SECRETISH + r")(=|\s+)(?!/)(\S+)")
_SHA256 = re.compile(r"[0-9a-f]{64}")
_FINGERPRINT = "SHA256:"  # SHA256:<43 base64 characters>, a public fingerprint the Owner compares: kept


def _redact(match: re.Match) -> str:
    text = match.group(0)
    if _HEX.fullmatch(text):
        return text  # a sha256 digest is public
    start = match.start()
    if len(text) == 43 and match.string[max(0, start - len(_FINGERPRINT)) : start] == _FINGERPRINT:
        return text  # a host-key or key fingerprint is public; anything else base64 is not
    return "[redacted]"


def _scrub_line(line: str) -> str:
    line = _ASSIGNED.sub(lambda m: f"{m.group(1)}=[redacted]", line)
    line = _QUOTED.sub(
        lambda m: f"{m.group(1)}{m.group(2)}{m.group(1)}{m.group(3)}{m.group(4)}[redacted]{m.group(4)}", line
    )
    line = _FLAG.sub(lambda m: f"{m.group(1)}{m.group(2)}[redacted]", line)
    return _B64_RUN.sub(_redact, line)


def scrub(lines: list[str]) -> str:
    """The session's output as kept on the row: no PEM block, no base64 run of 40 characters or more (a key blob)
    except a lowercase hex digest or a ``SHA256:`` fingerprint (public, the Owner compares them), no
    ``*PASS*/*SECRET*/*TOKEN*/*KEY*=value``, no ``"password": "…"``-style quoted value, no ``--token value`` flag value,
    no control character; each line at most ``LOG_LINE`` characters, the last ``LOG_LINES`` lines. The result line's
    ``reason`` gets the same."""
    out, pem = [], False
    for raw in lines or []:
        line = _CONTROL.sub("", str(raw))
        if "-----BEGIN" in line:
            pem = True
        if pem:
            if "-----END" in line:
                pem = False
            out.append("[redacted]")
            continue
        out.append(_scrub_line(line)[:LOG_LINE])
    return "\n".join(out[-LOG_LINES:])


REPORT_KEY_RECORDED, REPORT_KEY_EMPTY, REPORT_KEY_ABSENT, REPORT_KEY_INVALID = "recorded", "empty", "absent", "invalid"
_REPORT_KEY = re.compile(r"sha256:[0-9a-f]{64}")


@dataclass(frozen=True)
class Result:
    ok: bool
    status: str = ""
    exit_code: int | None = None
    changed: int | None = None
    floor: str = ""
    release_key: str = ""
    reason: str = ""
    report_fingerprint: str = ""  # the report-signing key's public fingerprint, only in the exact form
    report_fingerprint_code: str = REPORT_KEY_ABSENT


def _report_key(data: dict) -> tuple[str, str]:
    """The result line's ``report_key_fingerprint`` (GAP 4c; platform #219): exactly ``sha256:<64 lowercase hex>``
    (``finance.report_signature.fingerprint``), or "" when the setup stopped before the key step; missing on an older
    setup. Anything else (null, another type, case or length) is ignored as missing, with its own code."""
    if "report_key_fingerprint" not in data:
        return "", REPORT_KEY_ABSENT
    value = data["report_key_fingerprint"]
    if isinstance(value, str) and value == "":
        return "", REPORT_KEY_EMPTY
    if isinstance(value, str) and _REPORT_KEY.fullmatch(value):
        return value, REPORT_KEY_RECORDED
    return "", REPORT_KEY_INVALID


def _reject_constant(value: str):
    raise ValueError("non-standard JSON constant")


def _result_line(lines: list[str], tool: str) -> dict | None:
    """A platform script's result line: the LAST line, one JSON object with ``step`` "result", its own ``tool``, a
    ``status`` of "ok" or "failed" and a whole ``exit_code`` (strict types). None for anything else: a failure."""
    if not lines:
        return None
    try:
        data = json.loads(lines[-1], parse_constant=_reject_constant)
    except ValueError:
        return None
    if not isinstance(data, dict) or data.get("step") != "result" or data.get("tool") != tool:
        return None
    if data.get("status") not in ("ok", "failed") or type(data.get("exit_code")) is not int:
        return None
    return data


def parse_result(lines: list[str]) -> Result | None:
    """The setup's result line: the LAST line, one JSON object with ``step`` "result" and ``tool`` "edtech-ops-setup"
    (platform EDTECH_OPS.md). None when it is missing or does not parse: a failure. Only ``status`` and ``exit_code``
    decide (``ok`` is ``status == "ok"`` with ``exit_code == 0``, both of strict types); ``reason`` is kept as text."""
    data = _result_line(lines, "edtech-ops-setup")
    if data is None:
        return None
    status, code = data["status"], data["exit_code"]
    changed = data.get("changed")
    floor, key, reason = data.get("floor"), data.get("release_key"), data.get("reason")
    report_key, report_key_code = _report_key(data)
    return Result(
        ok=status == "ok" and code == 0,
        status=status,
        exit_code=code,
        changed=changed if type(changed) is int else None,
        floor=floor[:10] if isinstance(floor, str) else "",
        release_key=key[:12] if isinstance(key, str) else "",
        reason=_text(reason, 300),
        report_fingerprint=report_key,
        report_fingerprint_code=report_key_code,
    )


def _text(value, limit: int) -> str:
    """A display field of a result line: a string, control characters out, scrubbed, at most ``limit`` characters."""
    return _scrub_line(_CONTROL.sub("", value))[:limit] if isinstance(value, str) else ""


@dataclass(frozen=True)
class Baseline:
    ok: bool
    summary: dict


def parse_baseline(lines: list[str]) -> Baseline | None:
    """The baseline's result line (GAP 4b; platform EDTECH_OPS.md "Baseline before setup"): the LAST line, one JSON
    object with ``step`` "result" and ``tool`` "server-baseline". None when it is missing or does not parse: a failure.
    Only ``status`` and ``exit_code`` decide (strict types, as :func:`parse_result`); the rest is a summary for the
    Owner (``installed`` as a count), ``reason`` scrubbed display text, never parsed."""
    data = _result_line(lines, "server-baseline")
    if data is None:
        return None
    status, code = data["status"], data["exit_code"]
    changed, installed = data.get("changed"), data.get("installed")
    names = installed if isinstance(installed, list) and all(isinstance(n, str) for n in installed) else None
    summary = {
        "status": status,
        "exit_code": code,
        "changed": changed if type(changed) is int else None,
        "installed": len(names) if names is not None else None,
        "docker": _text(data.get("docker"), 16),
        "compose": _text(data.get("compose"), 16),
        "swap": _text(data.get("swap"), 10),
        "ssh_include": _text(data.get("ssh_include"), 10),
        "timezone": _text(data.get("timezone"), 64),
        "reason": _text(data.get("reason"), 300),
    }
    return Baseline(ok=status == "ok" and code == 0, summary=summary)


def _count(value) -> int | None:
    """A whole number, or how many names a list holds; None for anything else."""
    if isinstance(value, list):
        return len(value) if all(isinstance(item, str) for item in value) else None
    return value if type(value) is int else None


@dataclass(frozen=True)
class Stage:
    """One root step after the setup: its state, limit and script, and the result line's fields kept for the Owner."""

    state: str
    limit: timedelta
    tool: str
    words: tuple[str, ...]  # short text fields
    counts: tuple[str, ...]  # whole numbers, and lists as their length
    digests: tuple[str, ...] = ()  # a sha256 in hex: public, kept whole
    exits: dict[int, str] = field(default_factory=dict)  # exit codes that mean something of their own: a failure code


# In the order they run (docs/design/prepare-server.md §9). A step runs only for a release that brings its files.
STAGES: dict[str, Stage] = {
    ServerPrepareStage.Name.APP.value: Stage(
        P.APP, APP_LIMIT, "server-app",
        words=("deploy_user", "sudo", "password", "media_owner"), counts=("owner_keys", "files", "kept", "added"),
    ),
    ServerPrepareStage.Name.ENV.value: Stage(
        P.ENV, ENV_LIMIT, "server-env",
        words=("env", "env_prod", "compose_config"), counts=("kept", "nproc"), digests=("sealed_sha256",),
    ),
    ServerPrepareStage.Name.SITES.value: Stage(
        P.SITES, SITES_LIMIT, "server-sites",
        words=("dns", "cert", "cert_expiry", "renew_dry_run", "reload"), counts=("sites", "kept", "added"),
        exits={3: "sites_dns_not_ready", 4: "sites_certificate_later"},
    ),
    ServerPrepareStage.Name.HARDEN.value: Stage(
        P.HARDEN, HARDEN_LIMIT, "server-harden",
        words=("ufw", "sshd", "reload"), counts=("owner_keys",), exits={5: "harden_lockout"},
    ),
}  # fmt: skip
STAGE_AUDIT = (("status", "status"), ("exit", "exit_code"), ("changed", "changed"))


@dataclass(frozen=True)
class StageResult:
    ok: bool
    summary: dict


def parse_stage(stage: Stage, lines: list[str]) -> StageResult | None:
    """A step's result line, read as the setup's: only ``status`` and ``exit_code`` decide; the rest is a summary."""
    data = _result_line(lines, stage.tool)
    if data is None:
        return None
    summary = {"status": data["status"], "exit_code": data["exit_code"], "changed": _count(data.get("changed"))}
    summary |= {name: _text(data.get(name), 24) for name in stage.words}
    summary |= {name: _count(data.get(name)) for name in stage.counts}
    digests = {name: data.get(name) for name in stage.digests}
    for name, value in digests.items():
        summary[name] = value if isinstance(value, str) and _SHA256.fullmatch(value) else ""
    summary["reason"] = _text(data.get("reason"), 300)
    return StageResult(ok=data["status"] == "ok" and data["exit_code"] == 0, summary=summary)


def record_baseline(prepare_id, outcome, *, refusal: str = "") -> bool:
    """The baseline's outcome. True when it ended ``ok`` (its result line says so and the session exited 0): the setup
    is next (``running``, claimed by the same job). Anything else ends the prepare ``failed``: nothing else runs, and
    the provisioning key stays usable for "Run again" until its 24 h, as after a failed setup."""
    with transaction.atomic():
        row = _lock(prepare_id)
        if row is None or row.state != P.BASELINE:
            return False
        if outcome is None:
            _end(row, refusal or "worker_error")
            _finished_event(row)
            return False
        row.baseline_exit_status, row.lost = outcome.exit_status, bool(outcome.lost)
        row.baseline_log = scrub(outcome.lines)
        parsed = parse_baseline(outcome.lines)
        if parsed is not None:
            row.baseline = parsed.summary
        if outcome.lost:
            code = "baseline_lost"
        elif parsed is None:
            code = "baseline_no_result"
        elif not parsed.ok or outcome.exit_status != 0:
            code = "baseline_failed"
        else:
            code = ""
        if code:
            _end(row, code)
            _finished_event(row)
            return False
        row.state, row.deadline, row.claimed_at = P.RUNNING, timezone.now() + QUEUE_LIMIT, None
        row.version += 1
        row.save()
        return True


def record_run(prepare_id, outcome, *, refusal: str = "") -> bool:
    """The setup's outcome. True when it ended ``ok`` (the server is now ``provisioned``); then the key goes."""
    with transaction.atomic():
        row = _lock(prepare_id)
        if row is None or row.state != P.RUNNING:
            return False
        if outcome is None:
            _end(row, refusal or "worker_error")
            _finished_event(row)
            return False
        row.exit_status, row.lost = outcome.exit_status, bool(outcome.lost)
        row.log = scrub(outcome.lines)
        result = parse_result(outcome.lines)
        if result is not None:
            row.result_status, row.result_exit_code, row.result_changed = (
                result.status,
                result.exit_code,
                result.changed,
            )
            row.result_floor, row.result_release_pin, row.result_reason = (
                result.floor, result.release_key, result.reason,
            )  # fmt: skip
            row.result_report_fingerprint_code = result.report_fingerprint_code
            if constant_time_equals(result.report_fingerprint_code, REPORT_KEY_INVALID):
                logger.warning("prepare %s: report_key_fingerprint ignored (report_key_invalid)", row.pk)
        if outcome.lost:
            code = "lost"
        elif result is None:
            code = "no_result_line"
        elif not result.ok or outcome.exit_status != 0:
            code = "setup_failed"
        else:
            code = ""
        if code:
            _end(row, code)
            _finished_event(row)
            return False
        row.result_report_fingerprint = result.report_fingerprint  # kept only from a setup that ended ok
        server = _lock_server(row.server_id)
        if server.status == Server.Status.PLANNED:
            server.status = Server.Status.PROVISIONED
            server.version += 1
            server.save(update_fields=["status", "version", "updated_at"])
        _next_stage(row, after=None)
        return True


def _next_stage(row: ServerPrepare, *, after: str | None) -> None:
    """The step after ``after`` (None: the setup), or ``closing`` when the release brings no other. Only the prepare's
    own stored files say what it brings, so a release that changed meanwhile cannot skip a step."""
    names = list(STAGES)
    left = names if after is None else names[names.index(after) + 1 :]
    # guard: unscoped-ok: the files of the prepare this transaction holds locked
    brings = ServerPrepareFile.objects.filter(prepare=row, name__startswith=ServerPrepareFile.FILES).exists()
    row.state = STAGES[left[0]].state if left and brings else P.CLOSING
    row.deadline, row.claimed_at = timezone.now() + QUEUE_LIMIT, None
    row.version += 1
    row.save()


def record_stage(prepare_id, name: str, outcome, *, refusal: str = "") -> bool:
    """A step's outcome, decided as the setup's: ``ok`` only when its result line says so and the session exited 0.
    Anything else ends the prepare ``failed``; the provisioning key stays for "Run again" until its 24 h."""
    stage = STAGES[name]
    with transaction.atomic():
        row = _lock(prepare_id)
        if row is None or row.state != stage.state:
            return False
        # guard: unscoped-ok: the step of the prepare this transaction holds locked
        kept = ServerPrepareStage.objects.get(prepare=row, name=name)
        kept.finished_at = timezone.now()
        code = refusal or "worker_error"
        if outcome is not None:
            kept.exit_status, kept.lost, kept.log = outcome.exit_status, bool(outcome.lost), scrub(outcome.lines)
            parsed = parse_stage(stage, outcome.lines)
            kept.summary = {} if parsed is None else parsed.summary
            if kept.summary.get("sealed_sha256"):  # which key it was sealed to: the panel sent it
                kept.summary["sealed_to"] = envbackup.configured_tag()
            if outcome.lost:
                code = f"{name}_lost"
            elif parsed is None:
                code = f"{name}_no_result"
            elif parsed.ok and outcome.exit_status == 0:
                code = ""
            else:  # an exit code of its own counts only when the result line and the session agree on it
                agreed = parsed.summary["exit_code"] == outcome.exit_status and parsed.summary["status"] == "failed"
                code = (stage.exits.get(outcome.exit_status) if agreed else None) or f"{name}_failed"
        kept.save()
        if code:
            _end(row, code)
            _finished_event(row)
            return False
        _next_stage(row, after=name)
        return True


def claim_close(prepare_id) -> Claim | None:
    with transaction.atomic():
        row = _lock(prepare_id)
        if row is None or row.state != P.CLOSING or row.claimed_at is not None:
            return None
        row.claimed_at = timezone.now()
        row.deadline = row.claimed_at + CLOSE_LIMIT  # the step's own limit starts now (QUEUE_LIMIT)
        row.save(update_fields=["claimed_at", "deadline", "updated_at"])
        return Claim(row.pk, row.server_id, row.release_id)


def record_close(prepare_id, removed: bool, *, refusal: str = "") -> None:
    """``removed``: root now refuses the panel's key and the private key is destroyed → ``ok``. Else ``key_left``,
    with the critical alert: the server is provisioned, but no first deploy is offered."""
    with transaction.atomic():
        row = _lock(prepare_id)
        if row is None or row.state != P.CLOSING:
            return
        now = timezone.now()
        row.claimed_at, row.deadline = None, None
        row.version += 1
        if removed:
            row.state, row.root_line_removed, row.finished_at = P.OK, True, now
            row.save()
            _pin_report_key(row)
            _finished_event(row)
            return
        row.state = P.KEY_LEFT
        row.save()
        label = row.server.label
        fleet.ssh_event(
            "server.prepare_key_left",
            actor=audit.SYSTEM,
            server_id=row.server_id,
            details=_details(row, cause=refusal or "still_accepted"),
            alert_text=(
                f"Server {label} is prepared, but root still accepts the panel's provisioning key. Remove the line "
                f"ending cp-bootstrap-{label} from /root/.ssh/authorized_keys, then use Remove the key again."
            ),
            owners=(f"Server {label}: the panel's root key is still on it", "Open the server's Prepare dialog."),
        )


def tick(now=None) -> int:
    """Beat (with the deploy tick): a step still in progress past its deadline ends ``failed`` / ``timeout`` (a key
    removal: ``key_left``, fail closed); a ``key_left`` whose provisioning key was destroyed at its 24 h ends ``ok``
    without ``root_line_removed`` (the line left on the server is useless; the critical alert stays until the Owner
    removes it by hand and acknowledges the alert)."""
    now = now or timezone.now()
    # guard: unscoped-ok: system sweep over prepares past their deadline
    rows = ServerPrepare.objects.filter(state__in=ServerPrepare.ACTIVE, deadline__lte=now)
    late = list(rows.exclude(state=P.KEY_LEFT).values_list("pk", "state"))
    done = 0
    for pk, state in late:
        if state == P.CLOSING:
            record_close(pk, False, refusal="timeout")
        else:
            _fail(pk, "timeout")
        done += 1
    # guard: unscoped-ok: system sweep over prepares whose root key is still on the server
    for row in ServerPrepare.objects.filter(state=P.KEY_LEFT).only("pk", "server_id"):
        if fleet.active_ssh_key(row.server_id, ServerCredential.Kind.SSH_BOOTSTRAP) is None:
            with transaction.atomic():
                locked = _lock(row.pk)
                if locked is None or locked.state != P.KEY_LEFT:
                    continue
                locked.state, locked.finished_at = P.OK, now
                locked.version += 1
                locked.save()
                _pin_report_key(locked)
                done += 1
    return done
