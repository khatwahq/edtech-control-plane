"""``remote``: the panel's whole SSH surface, exactly ``deploy``, ``dry_run``, ``bootstrap``, ``install_features``,
``rotate_features`` (GAP 7), the four steps of "prepare a new server", ``prepare_scan``, ``prepare_baseline``
(GAP 4b), ``prepare`` and ``prepare_close`` (GAP 4, docs/design/prepare-server.md), and the two panel-endpoints verbs,
``endpoints_show`` and ``endpoints_update`` (GAP 15, deployments.endpoints) (ARCHITECTURE.md §4, design/phase-3.md §2,
§3.6). Runs only in the ssh-worker, the one process with ``SSH_KEK``; anywhere else every call is refused before it
reads a key.

Parameters are model ids and enums only (and, for ``deploy``, the registry password, and for ``video_install_change``
the video library's values, which go to stdin and nowhere else; ``install_features`` reads the signed
file's bytes from its ``FeatureFile`` row and sends them on stdin;
``rotate_features`` reads a ``MacRotation`` row's bytes and its paired file's, and sends both on
one stdin).
``deploy`` and ``dry_run`` send deploy.sh's P10 frame (:func:`_frame`): the token line, then the ``release.json`` and
its signature that the mirror stored on the ``Release`` row, length-prefixed; never logged. No
function takes a command, a host or a version string: the version is the ``Release`` row's tag, the address
and the host-key pin are read from the ``Server`` row **at connect time** (review note 14), and the command is built
by ``remote.actions`` from an enum and checked values, then checked again against the dispatcher's own pattern.

Before any connection, every call re-reads and checks (ARCHITECTURE.md §3, "ssh-worker re-validation"; the deploy
pre-checks, approvals and the job lock arrive with the deploy engine, PR 3f):

- the server exists, is not archived or decommissioned, and is in a state that allows the action;
- its address is a public IP (``REMOTE_ALLOW_PRIVATE_ADDRESSES``: the throwaway-container test only);
- its host key is pinned: an unknown pin fails closed with ``server.host_key_mismatch`` and a critical alert;
- **no hold is running**: after a change of the address or the pin, SSH jobs wait 1 hour (§2.1);
- the server's key of the right kind is active (for a bootstrap: not destroyed and, for ``run`` and ``harden``, not
  past its 24 h);
- the release (deploy and dry-run) is not withdrawn and has no integrity alert, and its tag fits the version pattern.

During the connection the host key must match the pin before authentication; a changed key fails closed with the same
event and alert. Every call, refused or run, leaves exactly one event (``remote.command_run`` or
``remote.bootstrap_run``: the command name, the version, the exit status and the duration, never stdin or output).
Every bootstrap call also notifies all Owners, whatever its result.

The ssh-worker holds ``SSH_KEK`` and the database only (ARCHITECTURE.md §9): no ``DATA_KEK``, SMTP or Telegram. So
nothing here writes the audit chain, opens an alert or sends a notice: each event is a ``fleet.SshEvent`` row written
with what it describes, and the default worker records it, opens the alert and tells the Owners
(``fleet.services.chain_ssh_events``). The connection is refused either way: no alert ever waits for that.

Nothing here retries: a lost session is reported
as ``lost`` (the deploy engine maps it to ``unknown`` and the reconcile flow, WORKFLOWS.md §2.4).
"""

from __future__ import annotations

import hashlib
import io
import ipaddress
import logging
import tarfile
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from audit import services as audit
from deployments.models import (
    DemoPurgeServer,
    EndpointsJob,
    EnvCopyFetch,
    ServerPrepare,
    ServerPrepareFile,
    SiteSettingsJob,
    StageCheck,
)
from features.models import FeatureFile, MacRotation, SigningKey
from fleet import services as fleet
from fleet.models import Client, Server, ServerCredential
from releases import services as releases
from releases.models import MAX_RELEASE_JSON, Release
from releases.models import MAX_RELEASE_SIG as MAX_SIG
from vault import services as vault
from video.models import VideoLibraryJob

from . import actions, transport
from .actions import BootstrapMode, RemoteAction

__all__ = [
    "bootstrap",
    "client_config_change",
    "client_config_show",
    "deploy",
    "dry_run",
    "endpoints_show",
    "endpoints_update",
    "install_features",
    "prepare",
    "prepare_app",
    "prepare_baseline",
    "prepare_close",
    "prepare_env",
    "prepare_harden",
    "prepare_scan",
    "prepare_sites",
    "purge_demo_apply",
    "purge_demo_dry_run",
    "rotate_features",
    "server_env_seal",
    "set_stage_check",
    "set_stage_live",
    "video_install_change",
    "video_install_show",
]

logger = logging.getLogger(__name__)

SSH_PORT = 22  # the servers' sshd port (platform:SERVER_CONTRACT.md §3); the throwaway-container test changes it
TIMEOUTS = {
    RemoteAction.DEPLOY: 25 * 60,
    RemoteAction.DRY_RUN: 5 * 60,
    RemoteAction.BOOTSTRAP: 25 * 60,
    RemoteAction.INSTALL_FEATURES: 2 * 60,
    RemoteAction.FEATURES_ROTATE: 3 * 60,  # the installer reads stdin for up to 120 s, then verifies in a container
    RemoteAction.PREPARE_SCAN: 30,
    RemoteAction.PREPARE_BASELINE: 20 * 60,  # apt on a fresh VPS: the platform asks for at least 15 minutes
    RemoteAction.PREPARE: 15 * 60,
    RemoteAction.PREPARE_APP: 5 * 60,  # local files and one user: no network, no packages
    RemoteAction.PREPARE_ENV: 10 * 60,  # may install one package (age), and apt may wait 5 minutes for its lock
    RemoteAction.PREPARE_SITES: 10 * 60,  # Let's Encrypt: the certificate, then a renewal rehearsal
    RemoteAction.PREPARE_PING: 30,
    RemoteAction.PREPARE_HARDEN: 5 * 60,  # local settings only: no network, no packages
    RemoteAction.PREPARE_CLOSE: 2 * 60,
    # GAP 15: set waits up to 120 s for deploy.sh's lock, then re-tags and recreates the agent
    RemoteAction.ENDPOINTS_SHOW: 60,
    RemoteAction.ENDPOINTS_UPDATE: 5 * 60,
    RemoteAction.PURGE_DEMO_DRY_RUN: 3 * 60,
    RemoteAction.PURGE_DEMO_APPLY: 20 * 60,  # a database backup first
    RemoteAction.SET_STAGE_LIVE: 4 * 60,  # the server asks its own dry run first
    RemoteAction.SET_STAGE_CHECK: 60,
    RemoteAction.CLIENT_CONFIG_SHOW: 90,  # the running app reads its own file: a container command
    # waits for the lock, restarts the backend and waits for it; when it is not healthy, the same once more to go back
    RemoteAction.CLIENT_CONFIG_CHANGE: 15 * 60,
    RemoteAction.SERVER_ENV_SEAL: 3 * 60,
    RemoteAction.VIDEO_INSTALL_SHOW: 60,
    # as the contact details: a short wait for the lock, a restart, and the same once more to go back
    RemoteAction.VIDEO_INSTALL_CHANGE: 15 * 60,
}
DEPLOY_STATES = (Server.Status.PROVISIONED, Server.Status.READY, Server.Status.MAINTENANCE)
BOOTSTRAP_STATES = (Server.Status.PROVISIONED,)  # run and harden; close runs in any state while the key exists
PASSWORD_MIN, PASSWORD_MAX = 16, 256
MISMATCH = fleet.HOST_KEY_ALERT


class RemoteRefused(Exception):
    """Refused before or during the connection, with a stable ``code``. Nothing ran on the server."""

    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class _Target:
    server_id: uuid.UUID
    label: str
    address: str
    pinned: str
    credential: ServerCredential
    slug: str
    domain: str
    live: bool  # the client is Live: a prepare marks its server so, never UAT
    client_id: uuid.UUID | None


# --- the checks before any connection --------------------------------------------------------------------------------


def _require_ssh_worker() -> None:
    if not vault.ssh_kek_configured():
        raise RemoteRefused("not_ssh_worker")


def _public(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    return ip.is_global or bool(getattr(settings, "REMOTE_ALLOW_PRIVATE_ADDRESSES", False))


def _host_alarm(server_id, label: str, *, expected: str, presented: str, reason: str, command: str) -> None:
    """Fail closed, loudly: the event and a critical alert (Telegram too), recorded and opened by the default worker.
    The caller refuses the connection whatever happens here. Fingerprints are public."""
    if reason == "unknown":
        text = f"Server {label}: no SSH host key is pinned, so the panel refused to connect ({command})."
    else:
        text = (
            f"Server {label}: its SSH host key is not the pinned one (pinned {expected}, presented "
            f"{presented or 'none'}). The panel refused to connect ({command}). Check the server before anything."
        )
    with transaction.atomic():
        fleet.ssh_event(
            "server.host_key_mismatch",
            actor=audit.SYSTEM,
            server_id=server_id,
            details={
                "expected_fingerprint": expected,
                "presented_fingerprint": presented,
                "reason": reason,
                "command": command,
            },
            alert_text=text,
        )


def _target(server_id, action: str, kind: str, *, states, mode: str | None = None) -> _Target:
    """Re-reads the server, its pin, its hold and its key in one short transaction, and checks them."""
    with transaction.atomic():
        # guard: unscoped-ok: the ssh-worker re-reads the server it was asked to reach (a system action)
        server = Server.objects.select_related("client").filter(pk=server_id).first()
        if server is None:
            raise RemoteRefused("server_not_found")
        if server.archived_at is not None or server.status == Server.Status.DECOMMISSIONED:
            raise RemoteRefused("server_archived")
        if states is not None and server.status not in states:
            raise RemoteRefused("server_state")
        if not server.address or not _public(server.address):
            raise RemoteRefused("address_not_public")
        if fleet.host_hold_active(server):
            raise RemoteRefused("host_hold")
        credential = fleet.active_ssh_key(server.pk, kind)
        if credential is None:
            raise RemoteRefused("no_key")
        expired = credential.expires_at is None or credential.expires_at <= timezone.now()
        if kind in (ServerCredential.Kind.SSH_BOOTSTRAP,) and mode != BootstrapMode.CLOSE and expired:
            raise RemoteRefused("bootstrap_key_expired")
        client = server.client
        target = _Target(
            server.pk,
            server.label,
            server.address,
            server.ssh_host_key_fingerprint,
            credential,
            client.slug if client is not None else "",
            client.domain if client is not None else "",
            client is not None and (client.stage == Client.Stage.LIVE or client.went_live_at is not None),
            server.client_id,
        )
    if not target.pinned:
        _host_alarm(target.server_id, target.label, expected="", presented="", reason="unknown", command=action)
        raise RemoteRefused("host_key_unknown")
    return target


@dataclass(frozen=True)
class _Release:
    version: str
    release_json: bytes | None = field(default=None, repr=False)
    signature: bytes | None = field(default=None, repr=False)


def _release(release_id) -> _Release:
    """The release's tag (checked) and the ``release.json`` pair the mirror stored for it (P10), re-read here."""
    fields = ("tag", "withdrawn", "integrity_alert", "release_json", "release_json_sig", "release_json_sha256")
    # guard: unscoped-ok: the ssh-worker re-reads the release it was asked to deploy (a system action)
    release = Release.objects.filter(pk=release_id).values(*fields).first()
    if release is None:
        raise RemoteRefused("release_not_found")
    if release["withdrawn"] or release["integrity_alert"]:
        raise RemoteRefused("release_not_deployable")
    try:
        version = actions.check_version(release["tag"])
    except actions.InvalidArgument:
        raise RemoteRefused("invalid_version") from None
    body = None if release["release_json"] is None else bytes(release["release_json"])
    signature = None if release["release_json_sig"] is None else bytes(release["release_json_sig"])
    if signature is None:
        return _Release(version)  # an unsigned release (or none stored yet): the token line only, as before P10
    if body is None or hashlib.sha256(body).hexdigest() not in (release["release_json_sha256"],):
        raise RemoteRefused("release_json_mismatch")  # the row was written outside the mirror: never sent
    return _Release(version, body, signature)


def _token(password) -> bytes:
    """The per-deploy registry password: printable ASCII, no space or newline, 16 to 256 bytes; it is the frame's
    token line and is kept nowhere."""
    if (
        not isinstance(password, bytes)
        or not PASSWORD_MIN <= len(password) <= PASSWORD_MAX
        or not all(0x21 <= byte <= 0x7E for byte in password)
    ):
        raise RemoteRefused("invalid_password")
    return password


def _frame(token: bytes, release_json: bytes | None, signature: bytes | None) -> bytes:
    """deploy.sh's stdin, byte for byte (platform docs/DEPLOY_SCRIPT.md "Stdin"; P10):

    ``<token>\\n<L>\\n<release.json><S>\\n<release.json.sig>``, L and S the byte lengths in decimal ASCII, then stdin is
    closed (the transport does). Nothing else: no blank line before the token, no ``\\r``, no separator after either
    part (release.json's own final newline is one of its L bytes). Without a signature it is the token line alone,
    as before P10. ``token`` may be empty (a dry-run: its token line is never used). Never logged."""
    if b"\n" in token or b"\r" in token:
        raise RemoteRefused("invalid_password")
    if signature is None:
        return token + b"\n"
    if release_json is None or not 0 < len(release_json) <= MAX_RELEASE_JSON or not 0 < len(signature) <= MAX_SIG:
        raise RemoteRefused("release_json_mismatch")
    length, size = str(len(release_json)).encode("ascii"), str(len(signature)).encode("ascii")
    return b"".join((token, b"\n", length, b"\n", release_json, size, b"\n", signature))


# --- one connection --------------------------------------------------------------------------------------------------


def _private_key(target: _Target) -> bytes:
    try:
        return fleet.ssh_private_key(target.credential)
    except Exception:  # destroyed meanwhile, or does not decrypt: never say more
        raise RemoteRefused("key_unreadable") from None


def _connect_and_run(target: _Target, *, action: str, username: str, command: str, stdin: bytes, **watch):
    private_key = _private_key(target)
    try:
        return transport.run(
            address=target.address,
            port=SSH_PORT,
            username=username,
            private_key=private_key,
            pinned=target.pinned,
            command=command,
            stdin=stdin,
            timeout=TIMEOUTS[action],
            **watch,
        )
    except transport.HostKeyRefused as exc:
        _host_alarm(
            target.server_id, target.label, expected=target.pinned, presented=exc.presented, reason="changed",
            command=action,
        )  # fmt: skip
        raise RemoteRefused("host_key_mismatch") from None
    except transport.ConnectFailed as exc:
        raise RemoteRefused(exc.reason) from None
    finally:
        del private_key


def _record_command(server_id, action: str, version: str, *, outcome=audit.SUCCESS, result=None, refusal=None):
    details = {"command": action, "version": version}
    if result is not None:
        details.update(exit_status=result.exit_status, lost=result.lost, duration_ms=result.duration_ms)
    if refusal is not None:
        details["refusal"] = refusal
    with transaction.atomic():
        fleet.ssh_event("remote.command_run", actor=audit.SYSTEM, server_id=server_id, outcome=outcome, details=details)


def _dispatch(server_id, release_id, action: str, password=None, **watch) -> transport.Outcome:
    version = ""
    try:
        _require_ssh_worker()
        token = _token(password) if action == RemoteAction.DEPLOY else b""
        release = _release(release_id)
        version = release.version
        if action == RemoteAction.DRY_RUN and release.signature is None:
            stdin = b""  # nothing to verify: stdin closed at once, as before P10
        else:
            stdin = _frame(token, release.release_json, release.signature)
        builder = actions.deploy_command if action == RemoteAction.DEPLOY else actions.dry_run_command
        command = builder(version)
        target = _target(server_id, action, ServerCredential.Kind.SSH_EDTECH_OPS, states=DEPLOY_STATES)
        result = _connect_and_run(
            target, action=action, username=actions.EDTECH_OPS_USER, command=command, stdin=stdin, **watch
        )
    except RemoteRefused as exc:
        _record_command(server_id, action, version, outcome=audit.REFUSED, refusal=exc.code)
        raise
    _record_command(server_id, action, version, result=result)
    if action == RemoteAction.DRY_RUN and result.exit_status == 0:
        fleet.destroy_rotated_keys(server_id)  # the new key works: the rotated one goes (SECURITY §4.1)
    return result


# --- the surface: exactly these twelve --------------------------------------------------------------------------------


def deploy(
    server_id: uuid.UUID, release_id: uuid.UUID, registry_password: bytes,
    on_output: Callable[[bytes], None] | None = None,
) -> transport.Outcome:  # fmt: skip
    """``ssh edtech-ops@<server> deploy <release tag>``; on stdin the frame (:func:`_frame`): the registry password as
    the token line, then the release's stored ``release.json`` and signature (none for an unsigned release), then
    stdin closed. ``on_output`` sees stdout as it arrives (``remote.live_steps``): nothing sent or returned changes."""
    return _dispatch(server_id, release_id, RemoteAction.DEPLOY, registry_password, on_output=on_output)


def dry_run(server_id: uuid.UUID, release_id: uuid.UUID) -> transport.Outcome:
    """``ssh edtech-ops@<server> deploy <release tag> --dry-run``; on stdin the same frame with an EMPTY token line (a
    dry-run never pulls), so a server with the release key pinned verifies it; stdin closed at once for an unsigned
    release. After an exit 0 with a server's new (rotated) key, the key it replaced is destroyed."""
    return _dispatch(server_id, release_id, RemoteAction.DRY_RUN)


def _features_file(file_id, server_client_id) -> tuple[bytes, str]:
    """The signed file's bytes (checked: bounded) and its version, for the server's own client only."""
    # guard: unscoped-ok: the ssh-worker re-reads the file it was asked to deliver (a system action)
    row = FeatureFile.objects.filter(pk=file_id).values("client_id", "content", "version").first()
    if row is None:
        raise RemoteRefused("file_not_found")
    if server_client_id is None or row["client_id"] != server_client_id:
        raise RemoteRefused("file_not_for_server")
    try:
        return actions.check_features_stdin(bytes(row["content"])), str(row["version"])
    except actions.InvalidArgument:
        raise RemoteRefused("file_too_large") from None


def install_features(server_id: uuid.UUID, file_id: uuid.UUID) -> transport.Outcome:
    """``ssh edtech-ops@<server> features install``, the signed features file (at most 65 536 bytes) on stdin, then
    stdin closed (design/phase-3.md §3.6). The command is the literal: no argument. The file must be the server's own
    client's. Returns the outcome; the delivery engine reads only its one JSON result line
    (``deployments.delivery``)."""
    action, version = RemoteAction.INSTALL_FEATURES, ""
    try:
        _require_ssh_worker()
        command = actions.features_install_command()
        target = _target(server_id, action, ServerCredential.Kind.SSH_EDTECH_OPS, states=DEPLOY_STATES)
        # guard: unscoped-ok: the server's client, to check the file belongs to it
        client_id = Server.objects.filter(pk=server_id).values_list("client_id", flat=True).first()
        stdin, version = _features_file(file_id, client_id)
        result = _connect_and_run(target, action=action, username=actions.EDTECH_OPS_USER, command=command, stdin=stdin)
    except RemoteRefused as exc:
        _record_command(server_id, action, version, outcome=audit.REFUSED, refusal=exc.code)
        raise
    _record_command(server_id, action, version, result=result)
    return result


def _rotation_pair(rotation_id, file_id, server_client_id) -> tuple[bytes, str]:
    """GAP 7: the stdin of ``features rotate`` (``actions.rotation_stdin``) and the paired file's version: the Mac
    rotation's bytes and its paired file's, both of the server's own client, the file being that rotation's pair."""
    # guard: unscoped-ok: the ssh-worker re-reads the rotation it was asked to deliver (a system action)
    rotation = MacRotation.objects.filter(pk=rotation_id).values("client_id", "request_id", "content").first()
    # guard: unscoped-ok: the ssh-worker re-reads the paired file it was asked to deliver (a system action)
    row = FeatureFile.objects.filter(pk=file_id).values("client_id", "request_id", "content", "version").first()
    if rotation is None or row is None:
        raise RemoteRefused("file_not_found")
    owners = {rotation["client_id"], row["client_id"]}
    if server_client_id is None or owners != {server_client_id}:
        raise RemoteRefused("file_not_for_server")
    if rotation["request_id"] != row["request_id"]:
        raise RemoteRefused("file_not_the_pair")
    try:
        return actions.rotation_stdin(bytes(rotation["content"]), bytes(row["content"])), str(row["version"])
    except actions.InvalidArgument as exc:
        if exc.what == "rotation framing":
            raise RemoteRefused("rotation_framing") from None
        raise RemoteRefused("file_too_large") from None


def rotate_features(server_id: uuid.UUID, rotation_id: uuid.UUID, file_id: uuid.UUID) -> transport.Outcome:
    """``ssh edtech-ops@<server> features rotate`` (GAP 7; platform FEATURES_INSTALL.md "Key rotation"): on stdin the
    Mac-signed rotation file and then its paired features file, verbatim, then stdin closed. The command is the literal:
    no argument. Both must be the server's own client's, the file the rotation's pair. The same channel checks as every
    call; one ``remote.command_run`` event (never stdin or output)."""
    action, version = RemoteAction.FEATURES_ROTATE, ""
    try:
        _require_ssh_worker()
        command = actions.features_rotate_command()
        target = _target(server_id, action, ServerCredential.Kind.SSH_EDTECH_OPS, states=DEPLOY_STATES)
        # guard: unscoped-ok: the server's client, to check the rotation and the file belong to it
        client_id = Server.objects.filter(pk=server_id).values_list("client_id", flat=True).first()
        stdin, version = _rotation_pair(rotation_id, file_id, client_id)
        result = _connect_and_run(target, action=action, username=actions.EDTECH_OPS_USER, command=command, stdin=stdin)
    except RemoteRefused as exc:
        _record_command(server_id, action, version, outcome=audit.REFUSED, refusal=exc.code)
        raise
    _record_command(server_id, action, version, result=result)
    return result


def _owners_bootstrap(label: str, mode: str, outcome: str) -> tuple[str, str]:
    return (
        f"Server {label}: bootstrap {mode} {outcome}",
        f"The panel used the one-time root key of server {label} for the bootstrap step '{mode}': {outcome}. Every "
        "use of a bootstrap key is told to all Owners.",
    )


def bootstrap(server_id: uuid.UUID, mode: BootstrapMode) -> transport.Outcome:
    """``ssh root@<server> bash /root/edtech-bootstrap/bootstrap.sh <mode> <slug> <domain>`` with the one-time
    bootstrap key, stdin closed (WORKFLOWS.md §4). ``run`` and ``harden`` only while the server is ``provisioned``
    and the key is within its 24 h; ``close`` in any state while the key exists. After ``harden`` or ``close`` exits 0
    the panel checks that root now refuses the key and only then destroys it (close first, destroy second). Every call
    writes ``remote.bootstrap_run`` and notifies all Owners, whatever happened.

    The bundle upload (the sha256-checked platform files and this repository's ``bootstrap.sh``) is not built yet: the
    script must already be in place (PHASES.md, "3e")."""
    label, mode_value = str(server_id), str(mode)
    bootstrap_closed = False
    try:
        _require_ssh_worker()
        if mode not in BootstrapMode.values:
            raise RemoteRefused("invalid_mode")
        mode = BootstrapMode(mode)
        states = None if mode == BootstrapMode.CLOSE else BOOTSTRAP_STATES
        target = _target(
            server_id, RemoteAction.BOOTSTRAP, ServerCredential.Kind.SSH_BOOTSTRAP, states=states, mode=mode
        )
        label = target.label
        try:
            command = actions.bootstrap_command(mode, target.slug, target.domain)
        except actions.InvalidArgument as exc:
            raise RemoteRefused(f"invalid_{exc.what}") from None
        result = _connect_and_run(
            target, action=RemoteAction.BOOTSTRAP, username=actions.BOOTSTRAP_USER, command=command, stdin=b""
        )
        if mode in (BootstrapMode.HARDEN, BootstrapMode.CLOSE) and result.exit_status == 0:
            bootstrap_closed = _destroy_if_refused(target)
    except RemoteRefused as exc:
        code = exc.code
        with transaction.atomic():
            fleet.ssh_event(
                "remote.bootstrap_run", actor=audit.SYSTEM, server_id=server_id, outcome=audit.REFUSED,
                details={"mode": mode_value, "refusal": code},
                owners=_owners_bootstrap(label, mode_value, f"refused ({code})"),
            )  # fmt: skip
        raise
    status = "lost (no exit status)" if result.lost else f"exit {result.exit_status}"
    with transaction.atomic():
        fleet.ssh_event(
            "remote.bootstrap_run", actor=audit.SYSTEM, server_id=server_id,
            details={
                "mode": mode.value, "exit_status": result.exit_status, "lost": result.lost,
                "duration_ms": result.duration_ms, "bootstrap_closed": bootstrap_closed,
            },
            owners=_owners_bootstrap(label, mode.value, status),
        )  # fmt: skip
    return result


def _destroy_if_refused(target: _Target) -> bool:
    """Close first, destroy second (WORKFLOWS.md §4): the key is destroyed only once root refuses it."""
    try:
        private_key = _private_key(target)
    except RemoteRefused:
        return False
    try:
        refused = transport.login_refused(
            address=target.address,
            port=SSH_PORT,
            username=actions.BOOTSTRAP_USER,
            private_key=private_key,
            pinned=target.pinned,
        )
    except transport.HostKeyRefused as exc:
        _host_alarm(
            target.server_id, target.label, expected=target.pinned, presented=exc.presented, reason="changed",
            command=RemoteAction.BOOTSTRAP,
        )  # fmt: skip
        return False
    except transport.ConnectFailed:
        return False
    finally:
        del private_key
    if not refused:
        logger.warning("bootstrap key of server %s still accepted after the step; kept", target.server_id)
        return False
    return fleet.destroy_ssh_key(target.credential.pk, reason="bootstrap_done")


# --- GAP 4: prepare a new server (docs/design/prepare-server.md) ------------------------------------------------------

PREPARE_STATES = (Server.Status.PLANNED, Server.Status.PROVISIONED)


def _prepare_event(server_id, prepare_id, step: str, *, result=None, refusal: str = "", root: bool = False) -> None:
    """``remote.prepare_run``: one per session (or refusal). Every root session is told to all Owners."""
    details = {"prepare_id": str(prepare_id), "step": step}
    if result is not None:
        details.update(exit_status=result.exit_status, lost=result.lost, duration_ms=result.duration_ms)
    if refusal:
        details["refusal"] = refusal
    owners = None
    if root:
        status = f"refused ({refusal})" if refusal else (
            "lost (no exit status)" if result is None or result.lost else f"exit {result.exit_status}"
        )  # fmt: skip
        owners = (
            f"Server prepare: root step '{step}' {status}",
            f"The panel used a server's one-time provisioning key as root for the prepare step '{step}': {status}. "
            "Every use of that key is told to all Owners.",
        )
    with transaction.atomic():
        fleet.ssh_event(
            "remote.prepare_run", actor=audit.SYSTEM, server_id=server_id,
            outcome=audit.REFUSED if refusal else audit.SUCCESS, details=details, owners=owners,
        )  # fmt: skip


def prepare_scan(server_id: uuid.UUID, prepare_id: uuid.UUID) -> str:
    """The SHA256 fingerprint of the Ed25519 host key the server presents now: nothing is pinned for this one look, no
    login is tried and nothing runs (``transport.scan_host_key``). The caller compares it with the pin and shows it to
    the Owner. ``RemoteRefused`` when the server is not one that may be prepared or presented no key."""
    step = RemoteAction.PREPARE_SCAN
    try:
        _require_ssh_worker()
        with transaction.atomic():
            # guard: unscoped-ok: the ssh-worker re-reads the server it was asked to reach (a system action)
            server = Server.objects.filter(pk=server_id).first()
            if server is None:
                raise RemoteRefused("server_not_found")
            if server.archived_at is not None or server.status not in PREPARE_STATES:
                raise RemoteRefused("server_state")
            if not server.address or not _public(server.address):
                raise RemoteRefused("address_not_public")
            address = server.address
        try:
            presented = transport.scan_host_key(address=address, port=SSH_PORT)
        except transport.ConnectFailed as exc:
            raise RemoteRefused(exc.reason) from None
    except RemoteRefused as exc:
        _prepare_event(server_id, prepare_id, step, refusal=exc.code)
        raise
    _prepare_event(server_id, prepare_id, step)
    return presented


def _stored(prepare_id) -> tuple[dict[str, bytes], dict[str, bytes]]:
    """The prepare's stored files: its scripts by name, and the app step's files by role."""
    prefix = ServerPrepareFile.FILES
    # guard: unscoped-ok: the files of the prepare it was asked to run
    rows = ServerPrepareFile.objects.filter(prepare_id=prepare_id).values_list("name", "content")
    scripts = {name: bytes(content) for name, content in rows if not name.startswith(prefix)}
    return scripts, {name.removeprefix(prefix): bytes(body) for name, body in rows if name.startswith(prefix)}


def _prepare_files(prepare_id, release_id, *, app: bool = False) -> tuple[dict[str, bytes], dict[str, bytes]]:
    """The stored scripts and, for the app step, the files it installs: each checked again here against the release's
    stored, verified release.json. Any other step gets the scripts only."""
    # guard: unscoped-ok: the ssh-worker re-reads the release of the prepare it was asked to run (a system action)
    release = Release.objects.filter(pk=release_id).first()
    if release is None:
        raise RemoteRefused("release_not_deployable")
    try:
        listing = releases.listed_server_scripts(release)
        scripts, files = _stored(prepare_id)
        releases.check_server_scripts(listing, scripts)
        if not app:
            return scripts, {}
        pinned = releases.listed_server_files(release)
        if pinned is None:
            raise releases.ScriptsRefused("script_set_mismatch")  # the step runs only for a release that lists files
        releases.check_server_scripts(pinned[0], files)
    except releases.ScriptsRefused as exc:
        raise RemoteRefused(exc.code) from None
    return scripts, files


def _sums(members: dict[str, bytes]) -> bytes:
    lines = (f"{hashlib.sha256(members[name]).hexdigest()}  {name}\n" for name in sorted(members))
    return "".join(lines).encode("ascii")


def _features_key() -> str:
    """The public key the client's app checks its features files with: the panel's active signing key, or "" (the
    command refuses it: ``invalid_features_key``)."""
    # guard: unscoped-ok: the panel's one active signing key, its public part only
    return SigningKey.objects.filter(state=SigningKey.State.ACTIVE).values_list("public_key", flat=True).first() or ""


def _env_command(target: _Target) -> tuple[str, dict[str, bytes]]:
    """The env step's command and what goes next to the scripts: the recovery key's public half."""
    recipient = str(getattr(settings, "ENV_BACKUP_RECIPIENT", "") or "").strip()
    extra = {actions.PREPARE_RECIPIENT: actions.recipient_line(recipient)}
    registry, _hooks = _panel_endpoints()
    command = actions.prepare_env_command(target.slug, target.domain, _features_key(), registry)
    return command, extra


def _tar(scripts: dict[str, bytes], pubkey: str, files: dict[str, bytes], extra: dict[str, bytes]) -> bytes:
    """The stdin of a prepare command: a plain tar (no compression, fixed owner, mode and time) of the scripts, the
    edtech-ops public key line, for the app step its files (``files/<role>`` and their own ``SHA256SUMS``, which
    server-app.sh reads), what else a step needs (``extra``, a reserved name), and the panel's ``SHA256SUMS`` of all of
    them (checked on the server too)."""
    members = {actions.check_script_name(name): content for name, content in scripts.items()}
    members[actions.PREPARE_PUBKEY] = (pubkey.strip() + "\n").encode("ascii")
    members.update(extra)
    if files:
        members.update({actions.app_member(role): content for role, content in files.items()})
        members[actions.APP_FILES + actions.PREPARE_SUMS] = _sums(files)
    members[actions.PREPARE_SUMS] = _sums(members)
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w", format=tarfile.USTAR_FORMAT) as archive:
        for name in sorted(members):
            info = tarfile.TarInfo(name)
            info.size, info.mode, info.mtime, info.uid, info.gid = len(members[name]), 0o600, 0, 0, 0
            info.uname = info.gname = "root"
            archive.addfile(info, io.BytesIO(members[name]))
    return buffer.getvalue()


def _same_client(target: _Target, prepare_id) -> None:
    """The server is still the client's that the prepare was asked for. The claim checked it too, but the server can
    move between the two, and ``target`` is what the command is made of."""
    # guard: unscoped-ok: the client of the prepare the ssh-worker was asked to run (a system action)
    if not ServerPrepare.objects.filter(pk=prepare_id, client_id=target.client_id).exists():
        raise RemoteRefused("client_changed")


def _prepare_session(step: str, server_id, prepare_id, release_id) -> transport.Outcome:
    """One root session of a prepare with the server's one-time provisioning key and the tar of the release's checked
    scripts on stdin: ``step`` picks the one fixed command (the baseline's literal, or the setup's with the checked slug
    and ``--from``). Refused before any connection when anything is out of place: the server, its pin and hold, the key
    (and its 24 h), the edtech-ops key to install, ``REMOTE_PREPARE_FROM``, the release and every file's sha256."""
    try:
        _require_ssh_worker()
        scripts, files = _prepare_files(prepare_id, release_id, app=step == RemoteAction.PREPARE_APP)
        target = _target(
            server_id, step, ServerCredential.Kind.SSH_BOOTSTRAP, states=PREPARE_STATES, mode=BootstrapMode.RUN
        )
        _same_client(target, prepare_id)
        ops_key = fleet.active_ssh_key(server_id, ServerCredential.Kind.SSH_EDTECH_OPS)
        if ops_key is None:
            raise RemoteRefused("no_key")
        try:
            extra: dict[str, bytes] = {}
            people: list = []
            if step == RemoteAction.PREPARE_BASELINE:  # the release lists server-baseline.sh: _prepare_files checked it
                command = actions.prepare_baseline_command()
            elif step == RemoteAction.PREPARE_APP:
                command = actions.prepare_app_command(target.slug)
                people = fleet.access_keys.listed_lines()
                extra = {actions.PREPARE_OWNER_KEYS: actions.owner_key_lines([line for _pk, line in people])}
            elif step == RemoteAction.PREPARE_ENV:
                command, extra = _env_command(target)
            elif step == RemoteAction.PREPARE_SITES:
                email = str(getattr(settings, "ACME_CONTACT_EMAIL", "") or "").strip()
                command = actions.prepare_sites_command(target.slug, target.domain, email, target.address)
            elif step == RemoteAction.PREPARE_HARDEN:
                command = actions.prepare_harden_command(target.credential.public_key)
            else:
                # a setup without the flag (an older release) gets none: it would refuse it as unknown
                stage = ""
                if b"--stage)" in scripts["edtech-ops-setup.sh"]:
                    stage = "live" if target.live else "uat"  # a live client's server is never marked UAT
                cidr = str(getattr(settings, "REMOTE_PREPARE_FROM", "") or "")
                command = actions.prepare_command(target.slug, cidr, stage)
            stdin = actions.check_prepare_stdin(_tar(scripts, ops_key.public_key, files, extra))
        except actions.InvalidArgument as exc:
            raise RemoteRefused(f"invalid_{exc.what.replace(' ', '_')}") from None
        if people:
            fleet.access_keys.record_placements(server_id, [pk for pk, _line in people])
        result = _connect_and_run(target, action=step, username=actions.BOOTSTRAP_USER, command=command, stdin=stdin)
    except RemoteRefused as exc:
        _prepare_event(server_id, prepare_id, step, refusal=exc.code, root=True)
        raise
    _prepare_event(server_id, prepare_id, step, result=result, root=True)
    return result


def prepare_baseline(server_id: uuid.UUID, prepare_id: uuid.UUID, release_id: uuid.UUID) -> transport.Outcome:
    """GAP 4b, before the setup: ``ssh root@<server> <the baseline command>`` (``actions.prepare_baseline_command``:
    ``server-baseline.sh --swap 4``, no value from anyone) with the tar of the checked scripts on stdin. The baseline's
    output comes back, its JSON result line last (platform EDTECH_OPS.md "Baseline before setup")."""
    return _prepare_session(RemoteAction.PREPARE_BASELINE, server_id, prepare_id, release_id)


def prepare(server_id: uuid.UUID, prepare_id: uuid.UUID, release_id: uuid.UUID) -> transport.Outcome:
    """``ssh root@<server> <the prepare command>`` with the server's one-time provisioning key, the tar of the release's
    checked scripts on stdin (``actions.prepare_command``): the setup's output comes back, its JSON result line last."""
    return _prepare_session(RemoteAction.PREPARE, server_id, prepare_id, release_id)


def prepare_app(server_id: uuid.UUID, prepare_id: uuid.UUID, release_id: uuid.UUID) -> transport.Outcome:
    """After the setup: ``server-app.sh`` for the client's folder, with the release's checked files next to the scripts
    (``actions.prepare_app_command``). Its JSON result line comes last (platform EDTECH_OPS.md "Prepare stage S3")."""
    return _prepare_session(RemoteAction.PREPARE_APP, server_id, prepare_id, release_id)


def prepare_env(server_id: uuid.UUID, prepare_id: uuid.UUID, release_id: uuid.UUID) -> transport.Outcome:
    """After the app step: ``server-env.sh`` writes the production env files (``actions.prepare_env_command``). The
    secrets in them are made on the server; none is sent, and the script prints the names of the keys only."""
    return _prepare_session(RemoteAction.PREPARE_ENV, server_id, prepare_id, release_id)


def prepare_sites(server_id: uuid.UUID, prepare_id: uuid.UUID, release_id: uuid.UUID) -> transport.Outcome:
    """After the env files: ``server-sites.sh`` checks the four names' DNS on the server, then sets up the nginx sites
    and the certificate (``actions.prepare_sites_command``). Exit 3: DNS not ready, nothing changed; 4: try later."""
    return _prepare_session(RemoteAction.PREPARE_SITES, server_id, prepare_id, release_id)


def _prove_ops_login(server_id, prepare_id) -> None:
    """The panel's lasting login (``edtech-ops``) works now: ``ping`` runs nothing on the server. Root's login closes in
    the next session, so without this proof nobody but the listed people could reach the server again."""
    step = RemoteAction.PREPARE_PING
    try:
        _require_ssh_worker()
        target = _target(server_id, step, ServerCredential.Kind.SSH_EDTECH_OPS, states=PREPARE_STATES)
        _same_client(target, prepare_id)
        result = _connect_and_run(
            target, action=step, username=actions.EDTECH_OPS_USER, command=actions.PING, stdin=b""
        )
        if result.lost or result.exit_status != 0 or not actions.ping_ok(result.lines):
            raise RemoteRefused(actions.PING_FAILED)
    except RemoteRefused as exc:
        _prepare_event(server_id, prepare_id, step, refusal=exc.code)
        moved = exc.code == "client_changed"  # guard: not-a-secret: a refusal's fixed code
        raise RemoteRefused(exc.code if moved else actions.PING_FAILED) from None
    _prepare_event(server_id, prepare_id, step, result=result)


def prepare_harden(server_id: uuid.UUID, prepare_id: uuid.UUID, release_id: uuid.UUID) -> transport.Outcome:
    """The last step: the proof above, then ``server-harden.sh`` and the removal of the panel's own root key line in one
    root session (``actions.prepare_harden_command``). Exit 5: the script would lock everybody out, nothing changed."""
    _prove_ops_login(server_id, prepare_id)
    return _prepare_session(RemoteAction.PREPARE_HARDEN, server_id, prepare_id, release_id)


def prepare_close(server_id: uuid.UUID, prepare_id: uuid.UUID) -> bool:
    """The last step: as root with the provisioning key itself, remove every line holding that key from root's
    ``authorized_keys`` (``actions.prepare_close_command``), then check that root now REFUSES the key, and only then
    destroy it ("close first, destroy second", WORKFLOWS.md §4). True when the key was refused and destroyed. A login
    already refused (the Owner removed the line by hand) counts as removed."""
    step = RemoteAction.PREPARE_CLOSE
    result = None
    try:
        _require_ssh_worker()
        target = _target(
            server_id, step, ServerCredential.Kind.SSH_BOOTSTRAP, states=PREPARE_STATES, mode=BootstrapMode.CLOSE
        )
        try:
            command = actions.prepare_close_command(target.credential.public_key)
        except actions.InvalidArgument as exc:
            raise RemoteRefused(f"invalid_{exc.what}") from None
        try:
            result = _connect_and_run(target, action=step, username=actions.BOOTSTRAP_USER, command=command, stdin=b"")
        except RemoteRefused as exc:
            if exc.code not in ("auth_refused",):
                raise
    except RemoteRefused as exc:
        _prepare_event(server_id, prepare_id, step, refusal=exc.code, root=True)
        return False
    _prepare_event(server_id, prepare_id, step, result=result, root=True)
    if result is not None and result.exit_status != 0:
        return False
    return _destroy_if_refused(target)


# --- GAP 15: the panel endpoints a server holds (deployments.endpoints) ------------------------------------------


def _panel_endpoints() -> tuple[str, str]:
    """The panel's own values (``fleet.endpoints.configured``), checked by the platform's rules: never a value typed by
    a person. ``RemoteRefused`` (``not_configured``, ``invalid_registry_host``, ``invalid_hooks_base_url``)
    otherwise."""
    code = fleet.endpoint_rules.problem()
    if code:
        raise RemoteRefused(code)
    return fleet.endpoint_rules.configured()


def _endpoints(server_id, action: str, command: str, stdin: bytes) -> transport.Outcome:
    target = _target(server_id, action, ServerCredential.Kind.SSH_EDTECH_OPS, states=DEPLOY_STATES)
    return _connect_and_run(target, action=action, username=actions.EDTECH_OPS_USER, command=command, stdin=stdin)


def endpoints_show(server_id: uuid.UUID, job_id: uuid.UUID) -> transport.Outcome:
    """``ssh edtech-ops@<server> panel-endpoints show``, stdin closed at once: the server prints its current values as
    its result line and changes nothing. ``job_id`` names the panel's record of the look (checked to be this
    server's)."""
    action = RemoteAction.ENDPOINTS_SHOW
    try:
        _require_ssh_worker()
        _endpoints_job(job_id, server_id, EndpointsJob.Action.SHOW)
        result = _endpoints(server_id, action, actions.endpoints_show_command(), b"")
    except RemoteRefused as exc:
        _record_command(server_id, action, "", outcome=audit.REFUSED, refusal=exc.code)
        raise
    _record_command(server_id, action, "", result=result)
    return result


def _endpoints_job(job_id, server_id, kind: str) -> EndpointsJob:
    # guard: unscoped-ok: the ssh-worker re-reads the job it was asked to run (a system action)
    row = EndpointsJob.objects.filter(pk=job_id).first()
    if row is None or row.server_id != server_id or row.action != kind:
        raise RemoteRefused("job_not_found")
    return row


def endpoints_update(server_id: uuid.UUID, job_id: uuid.UUID) -> transport.Outcome:
    """``ssh edtech-ops@<server> panel-endpoints set`` with ONE line on stdin (``actions.endpoints_stdin``): the panel's
    own registry host and hooks base URL, read from its settings here and checked again, and refused
    (``values_changed``) unless they are still exactly the ones the Owner confirmed on the job."""
    action = RemoteAction.ENDPOINTS_UPDATE
    try:
        _require_ssh_worker()
        row = _endpoints_job(job_id, server_id, EndpointsJob.Action.SET)
        registry, hooks = _panel_endpoints()
        if (row.registry_host, row.hooks_base_url) != (registry, hooks):
            raise RemoteRefused("values_changed")
        try:
            stdin = actions.endpoints_stdin(registry, hooks)
        except actions.InvalidArgument as exc:
            raise RemoteRefused(f"invalid_{exc.what.replace(' ', '_')}") from None
        result = _endpoints(server_id, action, actions.endpoints_update_command(), stdin)
    except RemoteRefused as exc:
        _record_command(server_id, action, "", outcome=audit.REFUSED, refusal=exc.code)
        raise
    _record_command(server_id, action, "", result=result)
    return result


# --- the demo purge inside go-live (deployments.purge) -----------------------------------------------------------


def _purge(server_id, row_id, *, apply: bool) -> transport.Outcome:
    action = RemoteAction.PURGE_DEMO_APPLY if apply else RemoteAction.PURGE_DEMO_DRY_RUN
    try:
        _require_ssh_worker()
        # guard: unscoped-ok: the ssh-worker re-reads the job it was asked to run (a system action)
        row = DemoPurgeServer.objects.filter(pk=row_id, server_id=server_id).first()
        if row is None or (apply and not row.plan_sha256):  # an apply without its dry run is no job
            raise RemoteRefused("job_not_found")
        target = _target(server_id, action, ServerCredential.Kind.SSH_EDTECH_OPS, states=DEPLOY_STATES)
        try:
            stdin = actions.purge_demo_stdin(str(row.pk), target.slug, row.plan_sha256 if apply else "")
        except actions.InvalidArgument as exc:
            raise RemoteRefused(f"invalid_{exc.what.replace(' ', '_')}") from None
        result = _connect_and_run(
            target, action=action, username=actions.EDTECH_OPS_USER,
            command=actions.purge_demo_command(apply=apply), stdin=stdin,
        )  # fmt: skip
    except RemoteRefused as exc:
        _record_command(server_id, action, "", outcome=audit.REFUSED, refusal=exc.code)
        raise
    _record_command(server_id, action, "", result=result)
    return result


def purge_demo_dry_run(server_id: uuid.UUID, row_id: uuid.UUID) -> transport.Outcome:
    """``ssh edtech-ops@<server> purge-demo dry-run`` with ONE line on stdin (``actions.purge_demo_stdin``): what the
    purge would delete; nothing changes. ``row_id`` names the panel's record of the purge on this server (checked), and
    is the request id."""
    return _purge(server_id, row_id, apply=False)


def purge_demo_apply(server_id: uuid.UUID, row_id: uuid.UUID) -> transport.Outcome:
    """``ssh edtech-ops@<server> purge-demo apply``: the server backs its database up, then deletes. The digest sent is
    the one the row holds from its own dry run; refused (``job_not_found``) without one."""
    return _purge(server_id, row_id, apply=True)


def _set_stage(server_id, row_id, *, check: bool) -> transport.Outcome:
    action = RemoteAction.SET_STAGE_CHECK if check else RemoteAction.SET_STAGE_LIVE
    try:
        _require_ssh_worker()
        # guard: unscoped-ok: the ssh-worker re-reads the job it was asked to run (a system action)
        row = DemoPurgeServer.objects.filter(pk=row_id, server_id=server_id, purged=not check).first()
        if row is None and check:
            # guard: unscoped-ok: the same, a check asked for before go-live
            row = StageCheck.objects.filter(pk=row_id, server_id=server_id).first()
        if row is None:
            raise RemoteRefused("job_not_found")
        target = _target(server_id, action, ServerCredential.Kind.SSH_EDTECH_OPS, states=DEPLOY_STATES)
        try:
            stdin = actions.set_stage_stdin(str(row.pk), target.slug)
        except actions.InvalidArgument as exc:
            raise RemoteRefused(f"invalid_{exc.what.replace(' ', '_')}") from None
        result = _connect_and_run(
            target, action=action, username=actions.EDTECH_OPS_USER,
            command=actions.set_stage_command(check=check), stdin=stdin,
        )  # fmt: skip
    except RemoteRefused as exc:
        _record_command(server_id, action, "", outcome=audit.REFUSED, refusal=exc.code)
        raise
    _record_command(server_id, action, "", result=result)
    return result


def set_stage_live(server_id: uuid.UUID, row_id: uuid.UUID) -> transport.Outcome:
    """``ssh edtech-ops@<server> set-stage live`` with ONE line on stdin (``actions.set_stage_stdin``): the server is
    marked Live. ``row_id`` names the panel's record of the purge on this server, which must say it was purged
    (``job_not_found``)."""
    return _set_stage(server_id, row_id, check=False)


def set_stage_check(server_id: uuid.UUID, row_id: uuid.UUID) -> transport.Outcome:
    """``ssh edtech-ops@<server> set-stage check``: whether the server can be marked Live. Read only. ``row_id`` names
    a ``StageCheck``, or the panel's record of a purge that has not started on this server."""
    return _set_stage(server_id, row_id, check=True)


# --- the contact details and payment numbers of a client's site (deployments.site_settings) ----------------------


def _client_config(server_id, job_id, *, change: bool) -> transport.Outcome:
    action = RemoteAction.CLIENT_CONFIG_CHANGE if change else RemoteAction.CLIENT_CONFIG_SHOW
    try:
        _require_ssh_worker()
        # guard: unscoped-ok: the ssh-worker re-reads the job it was asked to run (a system action)
        row = SiteSettingsJob.objects.filter(pk=job_id, server_id=server_id).first()
        if row is None or (change and not row.sent):  # a change whose whole request was not written down is no job
            raise RemoteRefused("job_not_found")
        target = _target(server_id, action, ServerCredential.Kind.SSH_EDTECH_OPS, states=DEPLOY_STATES)
        try:
            if change:
                stdin = actions.client_config_change_stdin(str(row.pk), target.slug, row.expect_sha256, row.request)
            else:
                stdin = actions.client_config_show_stdin(str(row.pk), target.slug)
        except actions.InvalidArgument as exc:
            raise RemoteRefused(f"invalid_{exc.what.replace(' ', '_')}") from None
        result = _connect_and_run(
            target, action=action, username=actions.EDTECH_OPS_USER,
            command=actions.client_config_command(change=change), stdin=stdin,
            max_line=actions.CLIENT_CONFIG_LINE_MAX,
        )  # fmt: skip
    except RemoteRefused as exc:
        _record_command(server_id, action, "", outcome=audit.REFUSED, refusal=exc.code)
        raise
    _record_command(server_id, action, "", result=result)
    return result


def client_config_show(server_id: uuid.UUID, job_id: uuid.UUID) -> transport.Outcome:
    """``ssh edtech-ops@<server> client-config show`` with ONE line on stdin (``actions.client_config_show_stdin``): the
    values the site has, as its result line; nothing changes. ``job_id`` names the panel's record of the read, or of the
    change that reads first (checked to be this server's), and is the request id."""
    return _client_config(server_id, job_id, change=False)


def client_config_change(server_id: uuid.UUID, job_id: uuid.UUID) -> transport.Outcome:
    """``ssh edtech-ops@<server> client-config set``: the whole of both blocks as the job holds them
    (``deployments.site_changes.prepare``), and the digest of the file they were made from. The site's backend restarts.
    Refused (``job_not_found``) for a job that was not prepared."""
    return _client_config(server_id, job_id, change=True)


# --- a server's sealed env files (deployments.env_copies) --------------------------------------------------------


def server_env_seal(server_id: uuid.UUID, row_id: uuid.UUID) -> transport.Outcome:
    """``ssh edtech-ops@<server> server-env seal`` with ONE line on stdin (``actions.server_env_seal_stdin``): the
    server's env files come back sealed to the recipient that root fixed there; the panel cannot open them. ``row_id``
    names the panel's record of the fetch (checked to be this server's and under way); its request is the request id."""
    action = RemoteAction.SERVER_ENV_SEAL
    try:
        _require_ssh_worker()
        # guard: unscoped-ok: the ssh-worker re-reads the fetch it was asked to run (a system action)
        row = EnvCopyFetch.objects.filter(pk=row_id, server_id=server_id, state=EnvCopyFetch.State.RUNNING).first()
        if row is None:
            raise RemoteRefused("job_not_found")
        target = _target(server_id, action, ServerCredential.Kind.SSH_EDTECH_OPS, states=DEPLOY_STATES)
        recipient = str(getattr(settings, "ENV_BACKUP_RECIPIENT", "") or "").strip()
        try:
            stdin = actions.server_env_seal_stdin(str(row.request), target.slug, recipient)
        except actions.InvalidArgument as exc:
            raise RemoteRefused(f"invalid_{exc.what.replace(' ', '_')}") from None
        result = _connect_and_run(
            target, action=action, username=actions.EDTECH_OPS_USER, command=actions.SERVER_ENV_SEAL, stdin=stdin,
        )  # fmt: skip
    except RemoteRefused as exc:
        _record_command(server_id, action, "", outcome=audit.REFUSED, refusal=exc.code)
        raise
    _record_command(server_id, action, "", result=result)
    return result


# --- the video library's values on a client's server (video.library_setup) ---------------------------------------


def _video_install(server_id, job_id, values: actions.VideoValues | None) -> transport.Outcome:
    action = RemoteAction.VIDEO_INSTALL_SHOW if values is None else RemoteAction.VIDEO_INSTALL_CHANGE
    try:
        _require_ssh_worker()
        # guard: unscoped-ok: the ssh-worker re-reads the job it was asked to run (a system action)
        row = VideoLibraryJob.objects.filter(pk=job_id, state=VideoLibraryJob.State.RUNNING).first()
        if row is None or row.action not in (VideoLibraryJob.Action.SETUP, VideoLibraryJob.Action.ROTATE):
            raise RemoteRefused("job_not_found")
        target = _target(server_id, action, ServerCredential.Kind.SSH_EDTECH_OPS, states=DEPLOY_STATES)
        if target.client_id != row.client_id:
            raise RemoteRefused("client_changed")
        try:
            if values is None:
                stdin = actions.video_install_show_stdin(str(row.pk), target.slug)
            else:
                stdin = actions.video_install_change_stdin(str(row.pk), target.slug, values)
        except actions.InvalidArgument as exc:
            raise RemoteRefused(f"invalid_{exc.what.replace(' ', '_')}") from None
        result = _connect_and_run(
            target, action=action, username=actions.EDTECH_OPS_USER,
            command=actions.video_install_command(change=values is not None), stdin=stdin,
        )  # fmt: skip
    except RemoteRefused as exc:
        _record_command(server_id, action, "", outcome=audit.REFUSED, refusal=exc.code)
        raise
    _record_command(server_id, action, "", result=result)
    return result


def video_install_show(server_id: uuid.UUID, job_id: uuid.UUID) -> transport.Outcome:
    """``ssh edtech-ops@<server> video-install show`` with ONE line on stdin: which video values the server has, as
    fingerprints; nothing changes. ``job_id``: the setup under way, of this server's client; it is the request id."""
    return _video_install(server_id, job_id, None)


def video_install_change(server_id: uuid.UUID, job_id: uuid.UUID, values: actions.VideoValues) -> transport.Outcome:
    """``ssh edtech-ops@<server> video-install set`` with the values as ONE line on stdin, never logged or kept. The
    site's backend restarts, and the server goes back by itself when it is not healthy with them."""
    return _video_install(server_id, job_id, values)
