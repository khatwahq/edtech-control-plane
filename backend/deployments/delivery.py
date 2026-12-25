"""Features delivery (PR 3h; design/phase-3.md §3.6, §3.7; design/signer.md §5).

**The contract** (phase-3.md §3.6, fixed by the design): ``ssh edtech-ops@<server> features install`` with the signed
file on stdin (``remote.install_features``). The server prints ONE JSON result line,
``{"step":"features","status":"installed"|"unchanged"|"refused","version":…,"sha256":…,"reason":…}``: exit 0 for
installed or unchanged, a non-zero code per refusal. The codes are not fixed yet, so a refusal is read by its
``reason`` string, never by its number. The dispatcher answers 126 to a command it does not know: every server today
(the platform has not shipped the installer), mapped to ``server_cannot_receive_features``. Only that one line is read
(``parse_result``); the raw output is never stored.

**Confirmation.** (1) ``installed`` or ``unchanged`` with the expected version **and** sha256: ``confirmed``. A result
with another version or sha256 is ``failed`` (``mismatch``) with the critical ``features.file_mismatch`` alert. (2)
Optional: the server's own report of its features file (``reported_features``: the agent's pushed report, the panel's
only reading of a server's features state since decision 33) settles a lost (``unknown``) delivery when it reports that
version as valid, and gives the server's days left. Absent today: tolerated. It carries no sha256, so it settles only
the client's newest deliverable file, never on a server that mismatched that file, and closes no mismatch alert.

**Who delivers.** A person (``features.sign``, a client and a server reader, step-up ``features.deliver``: ``request``),
and the default worker's tick (``tick``): a renewal the signer signed (``renewal``, then ``renewal_retry`` every hour
until it is confirmed: a new delivery of the same bytes, which an equal version makes a no-op on the server), and a file
signed after its signing hold, or an un-suspend's file, which has no hold (owner, 17 Dec) (``hold_release``, once; a
suspend or un-suspend file then ``suspension_retry`` every hour until it is confirmed, PR 3i). A lost session ends as
``unknown`` and is never retried automatically, except by those hourly retries. A panel rotation's paired file
(``RotationFile``) is never delivered here (P-ROT Q7(b)).

**A Mac rotation** (GAP 7, design/signer.md §6.6): the paired file of a ``MacRotation`` goes only with its rotation,
``features rotate`` with the rotation's bytes and then the paired file's on one stdin (``remote.rotate_features``;
platform FEATURES_INSTALL.md "Delivery: the pair on one stdin"), so the server's features never go OFF in between. Its
delivery is a ``FeatureDelivery`` with ``mac_rotation`` set: the same pre-checks, the same one-job-per-server rule,
the same states. The tick sends it once when the signing hold ends (``hold_release``); an Owner may send it again
(``manual``, ``features.sign``, step-up ``features.deliver``). It is confirmed only when the installer answers
``rotated`` or ``unchanged`` for exactly those two byte strings (the rotation's sha256, the paired file's version and
sha256) and names the rotation's new key (``map_rotate``). Once every server of the client in service confirmed it,
the rotation is ``confirmed`` (``features.mac_rotation_confirmed``): the client's servers trust the panel's key. It is
``failed`` when the paired file fails, or when it expires before every server confirmed it
(``_fail_expired_rotations``).
The Mac key itself is retired only by the Owner's separate host command (``features_key mac-retired``).

**Pre-checks** (``check_delivery``, again in the ssh-worker before it connects): the client is not archived; the
server is the client's and in service; its host key is pinned; no host hold; an ``edtech-ops`` key; no other active
deployment or delivery on the server; the server runs a release (``server_has_no_release`` otherwise, for a person and
for the tick: the platform's installer verifies inside the running image, so a server with none would refuse the file
and could fail the very file its first gated deploy must ship). The file is the client's newest, not failed or
superseded, and not a rotation's paired file.

**The first gated deploy** (GAP 11b, docs/design/first-gated-deploy.md §4 steps 6-8): right after a first deploy of a
fresh server ends ``deployed``, the run's own record queues one ``first_deploy`` delivery of the deployment's
``first_gated_file`` (``create_first_deploy``), and the ssh-worker, still in the deployment's job, runs it. One that
never runs still ends with the alert (``abandon_first_deploy``, ``_expire``, ``_first_gated_orphans``). It is the one
delivery the busy rule and the "no release" rule let through (its server's release is the one just deployed, not
recorded yet). Its end is recorded on the deployment too (``deployment.first_gated_finished``); anything but a
confirmation opens the critical
``deployment.first_gated_features_failed`` ("deployed, gated modules OFF"): the Owner retries with a normal delivery,
which works now that the server runs a release.

**The file's state** (``features.FeatureFile``): ``delivered`` once a delivery reached its server's installer;
``confirmed`` once every server of the client in service has confirmed it (older files of the client become
``superseded``); ``failed`` once an installer refused it and every server of the client in service is known not to
hold it (``_fail_if_on_no_server``): no server confirmed it, none is queued, running, unknown or mismatched for it, and
each one's last answer for it was a refusal (or nothing it was sent ever reached it), or it expired unconfirmed
(``_fail_expired``). The client is then free for its next signing.
The signer's renewal re-signs the newest confirmed file's set, and refuses when a newer failed file removed a module
from it (``features.signer``): a failed file never brings a module back by a renewal.

**Renewal alerts** (critical, Telegram; deduplicated per client and cause, resolved when a newer file is confirmed):
not confirmed 1 hour after the 10-days-left point of the client's confirmed file; again at 3 days left; expired.

The ssh-worker has no ``DATA_KEK``, SMTP or Telegram: it writes the delivery's state and ``DeliveryEvent`` rows, and the
default worker (``chain_events``) records the audit events and opens or resolves the alerts.

Lock order, on every path (a person's delivery, the ssh-worker's ``claim`` and ``record``, the tick's ``_expire``,
``_settle_from_reports`` and automatic deliveries): the actor, the CLIENT, the FILE, the server rows, the DELIVERY rows,
the session, the step-up, the audit. A path that starts from a delivery id reads its client and file ids unlocked (they
never change) and locks in this order (``_lock_chain``); every row lock names its own table only (``of=("self",)``).
"""

from __future__ import annotations

import functools
import inspect
import json
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timedelta

from django.db import IntegrityError, connection, transaction
from django.db.models import Q
from django.utils import timezone

from accounts import services as accounts
from accounts.models import StaffUser
from audit import services as audit
from features.models import FeatureFile, MacRotation, RotationFile, SigningRequest
from fleet.models import CLIENT_READERS, SERVER_READERS, Client, Server
from monitoring.models import ServerHealth
from notifications import services as alerts
from notifications.models import Severity, Subject
from rbac import services as rbac

from . import prechecks
from .exceptions import CheckRefused, Conflict, Forbidden
from .models import DeliveryEvent, DeployEvent, Deployment, FeatureDelivery

logger = logging.getLogger(__name__)

SIGN = "features.sign"
PURPOSE = "features.deliver"  # the step-up purpose of a person's delivery
SSH_INSTALL = "remote.feature_jobs.install"
D = FeatureDelivery.State
T = FeatureDelivery.Trigger
F = FeatureFile.State
TERMINAL = (D.CONFIRMED, D.REFUSED, D.UNKNOWN, D.FAILED)

# --- the result line (the contract) ----------------------------------------------------------------------------------
RESULT_STEP = "features"
STATUSES = ("installed", "unchanged", "refused")
REASON = re.compile(r"[a-z0-9_]{1,40}")
SHA256 = re.compile(r"[0-9a-f]{64}")
MAX_VERSION = 2**63 - 1
CANNOT_RECEIVE = "server_cannot_receive_features"
CANNOT_RECEIVE_TEXT = "This server cannot receive features files yet: the platform's installer is not on it"
CANNOT_ROTATE = "server_cannot_rotate"  # GAP 7: the dispatcher answers 126 to ``features rotate``
CANNOT_ROTATE_TEXT = "This server cannot take a key rotation yet: its installer has no features rotate"
NOT_SENT = (CANNOT_RECEIVE, CANNOT_ROTATE)  # the dispatcher refused the command: the installer never saw the file
INSTALLER_REFUSED = "installer_refused"

# --- times -----------------------------------------------------------------------------------------------------------
RUN_LIMIT = timedelta(minutes=10)  # a running delivery with no result after this is unknown (the 2 min transport limit)
QUEUE_LIMIT = timedelta(minutes=30)  # a queued delivery the ssh-worker never claimed: failed, nothing ran
ORPHAN_AFTER = timedelta(minutes=10)  # GAP 11b: a first gated deploy that deployed with no delivery: not_started
RETRY_EVERY = timedelta(hours=1)  # a renewal not confirmed is delivered again
RENEW_AT = timedelta(days=10)
LATE = timedelta(hours=1)  # the renewal alert: not confirmed 1 h after the 10-days-left point
LAST_DAYS = timedelta(days=3)

# --- alerts ----------------------------------------------------------------------------------------------------------
DELIVERY_ALERT = "features.delivery_failed"
MISMATCH_ALERT = "features.file_mismatch"
RENEWAL_ALERT = "features.renewal_not_confirmed"
EXPIRED_ALERT = "features.expired"
MAC_KEY_ALERT = "features.mac_key_expiring"  # GAP 7: a server still on the Mac key, its Mac-signed file near expiry
RENEWAL_CAUSES = ("10_days", "3_days", "expired")
FIRST_GATED_ALERT = "deployment.first_gated_features_failed"  # GAP 11b: deployed, gated modules OFF (critical)


# --- the result line, read (pure functions) -------------------------------------------------------------------------


@dataclass(frozen=True)
class Result:
    status: str  # installed, unchanged, refused; "" when the line names another status
    version: int | None
    sha256: str
    reason: str  # checked: [a-z0-9_]{1,40}; "unreadable" when the line had another value; "" when none


def parse_result(lines: list[str]) -> Result | None:
    """The installer's one result line (a JSON object with ``"step": "features"``), checked field by field. None when
    there is no such line or more than one. Every other line is skipped and never kept."""
    found = []
    for line in lines:
        try:
            data = json.loads(line)
        except ValueError:
            continue
        if isinstance(data, dict) and data.get("step") == RESULT_STEP:
            found.append(data)
    if len(found) != 1:
        return None
    data = found[0]
    status = data.get("status") if data.get("status") in STATUSES else ""
    version = data.get("version")
    version = version if type(version) is int and 0 <= version <= MAX_VERSION else None
    sha = data.get("sha256")
    sha = sha if isinstance(sha, str) and SHA256.fullmatch(sha) else ""
    reason = data.get("reason")
    if reason is None or reason == "":
        reason = ""
    elif not isinstance(reason, str) or not REASON.fullmatch(reason):
        reason = "unreadable"
    return Result(status, version, sha, reason)


@dataclass(frozen=True)
class Mapped:
    state: str
    result: str
    severity: str | None
    reason: str = ""  # the installer's refusal reason


def map_install(exit_status: int | None, lost: bool, parsed: Result | None, *, version: int, sha256: str) -> Mapped:
    """The state of one ``features install``. Never assumes success: anything unexpected is ``unknown``."""
    if lost or exit_status is None:
        return Mapped(D.UNKNOWN, "lost", Severity.CRITICAL)
    if exit_status in (126,):
        return Mapped(D.REFUSED, CANNOT_RECEIVE, Severity.WARNING)
    if parsed is None:
        return Mapped(D.UNKNOWN, "no_result", Severity.CRITICAL)
    if exit_status == 0 and parsed.status in ("installed", "unchanged"):
        if parsed.version in (version,) and parsed.sha256 in (sha256,):
            return Mapped(D.CONFIRMED, parsed.status, None)
        return Mapped(D.FAILED, "mismatch", Severity.CRITICAL)
    if exit_status != 0 and parsed.status in ("refused",):
        return Mapped(D.REFUSED, INSTALLER_REFUSED, Severity.CRITICAL, parsed.reason or "unstated")
    return Mapped(D.UNKNOWN, "result_disagrees", Severity.CRITICAL)


# --- GAP 7: the result line of ``features rotate`` (platform FEATURES_INSTALL.md "Result line") ---------------------

ROTATE_STATUSES = ("rotated", "unchanged", "refused")
PAIRED_DONE = ("installed", "unchanged")
FINGERPRINT = re.compile(r"sha256:[0-9a-f]{64}")


@dataclass(frozen=True)
class RotateResult:
    status: str  # rotated, unchanged, refused; "" when the line names another status or is not a rotation's
    version: int | None  # the paired file's
    sha256: str  # the rotation file's
    paired_sha256: str
    paired_status: str  # installed, unchanged, refused, absent; "" otherwise
    new_fingerprint: str
    reason: str
    exit_code: int | None = None  # the installer's own report of its exit status (compared with the real one)


def _text(value, pattern) -> str:
    return value if isinstance(value, str) and pattern.fullmatch(value) else ""


def parse_rotate_result(lines: list[str]) -> RotateResult | None:
    """The installer's one result line for ``features rotate`` (``"step": "features"``, ``"kind": "rotation"``),
    checked field by field; None when there is no such line or more than one. Every other line is skipped, never kept.
    Fingerprints only: the line never carries a key."""
    found = []
    for line in lines:
        try:
            data = json.loads(line)
        except ValueError:
            continue
        if isinstance(data, dict) and data.get("step") == RESULT_STEP:
            found.append(data)
    if len(found) != 1:
        return None
    data = found[0]
    rotation = data.get("kind") == "rotation"
    status = data.get("status") if rotation and data.get("status") in ROTATE_STATUSES else ""
    version = data.get("version")
    version = version if type(version) is int and 0 <= version <= MAX_VERSION else None
    paired = data.get("paired_status")
    paired = paired if paired in (*PAIRED_DONE, "refused", "absent") else ""
    reason = data.get("reason")
    if reason is None or reason == "":
        reason = ""
    elif not isinstance(reason, str) or not REASON.fullmatch(reason):
        reason = "unreadable"
    code = data.get("exit_code")
    return RotateResult(
        status, version, _text(data.get("sha256"), SHA256), _text(data.get("paired_sha256"), SHA256), paired,
        _text(data.get("new_fingerprint"), FINGERPRINT), reason,
        code if type(code) is int and 0 <= code <= 255 else None,
    )  # fmt: skip


def map_rotate(exit_status: int | None, lost: bool, parsed: RotateResult | None, *, version: int, sha256: str,
               rotation_sha256: str, new_fingerprint: str) -> Mapped:  # fmt: skip
    """The state of one ``features rotate``. Confirmed only for ``rotated`` or ``unchanged`` with exit 0, the rotation's
    sha256, the paired file's version and sha256, the paired file installed (or already there) and the rotation's new
    key; any other answer with exit 0 is a ``mismatch``. Never assumes success: anything unexpected is ``unknown``."""
    if lost or exit_status is None:
        return Mapped(D.UNKNOWN, "lost", Severity.CRITICAL)
    if exit_status in (126,):
        return Mapped(D.REFUSED, CANNOT_ROTATE, Severity.WARNING)
    if parsed is None:
        return Mapped(D.UNKNOWN, "no_result", Severity.CRITICAL)
    if parsed.exit_code != exit_status:
        return Mapped(D.UNKNOWN, "result_disagrees", Severity.CRITICAL)  # the line's exit code is not the real one
    if exit_status == 0 and parsed.status in ("rotated", "unchanged"):
        same = (parsed.version, parsed.paired_sha256, parsed.sha256, parsed.new_fingerprint) == (
            version, sha256, rotation_sha256, new_fingerprint,
        )  # fmt: skip
        if same and parsed.paired_status in PAIRED_DONE:
            return Mapped(D.CONFIRMED, parsed.status, None)
        return Mapped(D.FAILED, "mismatch", Severity.CRITICAL)
    if exit_status != 0 and parsed.status in ("refused",):
        return Mapped(D.REFUSED, INSTALLER_REFUSED, Severity.CRITICAL, parsed.reason or "unstated")
    return Mapped(D.UNKNOWN, "result_disagrees", Severity.CRITICAL)


# --- what the server reports (confirmation (2), optional) -------------------------------------------------------------


def _stamp(value) -> datetime | None:
    if isinstance(value, int) and not isinstance(value, bool) and 0 < value < 2**40:
        return datetime.fromtimestamp(value, tz=timezone.get_current_timezone())
    if isinstance(value, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,6})?Z", value):
        try:
            return datetime.fromisoformat(value[:-1] + "+00:00")
        except ValueError:
            return None
    return None


@dataclass(frozen=True)
class Reported:
    version: int
    valid: bool
    expires_at: datetime | None
    suspended: bool | None  # None: not reported


def reported_features(server_id) -> Reported | None:
    """The server's own reading of its installed features file, from its last live report (``release.features``), or
    None when it reports none (today: no agent sends it). Read as the report schema has it (``state: "valid"``) and as
    phase-3.md §3.6 (2) proposes it (``valid``, ``suspended``); anything else is not a reading."""
    # guard: unscoped-ok: a system read of the server's last report, for the confirmation and days left
    current = ServerHealth.objects.filter(server_id=server_id).values_list("current", flat=True).first() or {}
    block = (((current.get("detail") or {}).get("release")) or {}).get("features")
    if not isinstance(block, dict):
        return None
    version = block.get("version")
    if type(version) is not int or not 0 <= version <= MAX_VERSION:
        return None
    valid = block.get("valid") is True or block.get("state") in ("valid",)
    suspended = block.get("suspended") if isinstance(block.get("suspended"), bool) else None
    return Reported(version, valid, _stamp(block.get("expires_at")), suspended)


def days_left(expires_at: datetime | None, now: datetime | None = None) -> int | None:
    if expires_at is None:
        return None
    return int((expires_at - (now or timezone.now())).total_seconds() // 86400)


def _cairo_day(value: datetime) -> str:
    local = timezone.localtime(value)  # settings.TIME_ZONE: Africa/Cairo
    return f"{local.day} {local:%b} {local.year}"


# --- pre-checks ------------------------------------------------------------------------------------------------------


def in_service(client_id):
    """The client's servers a file is delivered to: not archived, in service."""
    # guard: unscoped-ok: a system read of the client's servers, for delivery
    return Server.objects.filter(client_id=client_id, archived_at__isnull=True, status__in=prechecks.IN_SERVICE)


def on_mac_key(client_id) -> set:
    """GAP 7: the client's servers in service that still trust only the Mac key after a partly confirmed move (a Mac
    rotation ``partial``: it expired, or failed, after some servers confirmed it): those with no confirmed delivery of
    any file. Empty for every other client. Such a server gets no ordinary file (it would refuse a panel signature)
    and does not hold one back; only a new Mac rotation reaches it."""
    # guard: unscoped-ok: whether the client has a partly confirmed move (a system read)
    if not MacRotation.objects.filter(client_id=client_id, state=MacRotation.State.PARTIAL).exists():
        return set()
    # guard: unscoped-ok: the servers that confirmed any file of the client: they trust a panel key
    trusted = FeatureDelivery.objects.filter(client_id=client_id, state=D.CONFIRMED).values("server_id")
    return set(in_service(client_id).exclude(pk__in=trusted).values_list("pk", flat=True))


def open_rotation_of(file: FeatureFile) -> MacRotation | None:
    """GAP 7: the Mac rotation ``file`` is the paired file of, while that rotation is under way (held, signed,
    delivered): then the file goes only with it (``features rotate``). Once the rotation is confirmed its file is an
    ordinary file for the client's other servers (``features install``)."""
    pair = mac_rotation_of(file)
    return pair if pair is not None and pair.state in MacRotation.OPEN else None


def targets(file: FeatureFile):
    """The servers ``file`` is delivered to, and must be confirmed on to count as confirmed: every server of the client
    in service, except (GAP 7) those still on the Mac key (``on_mac_key``) for an ordinary file. A Mac rotation's paired
    file goes to the servers that confirmed no other file (the ones that trust no panel key yet)."""
    servers = in_service(file.client_id)
    if open_rotation_of(file) is not None:
        # guard: unscoped-ok: the servers that confirmed another file of the client (they trust a panel key already)
        other = FeatureDelivery.objects.filter(client_id=file.client_id, state=D.CONFIRMED).exclude(file=file)
        return servers.exclude(pk__in=other.values("server_id"))
    stranded = on_mac_key(file.client_id)
    return servers.exclude(pk__in=stranded) if stranded else servers


def mac_rotation_of(file: FeatureFile) -> MacRotation | None:
    """GAP 7: the Mac rotation ``file`` is the paired file of (its signing request's), or None."""
    # guard: unscoped-ok: whether the file is a Mac rotation's paired file (a system read)
    return MacRotation.objects.filter(request_id=file.request_id).first()


def check_file(file: FeatureFile, *, rotation: MacRotation | None = None, returned: bool = False) -> None:
    """The file a delivery may send (and the only one a server's report may confirm): the client's newest, not failed
    or superseded, not expired, not a panel rotation's paired file. GAP 7: a Mac rotation's paired file only with that
    rotation (``rotation``), while it waits for its delivery and has not expired; a ``rotation`` never with another
    file. ``returned``: for a server that came back (``returned_file``), the client's newest confirmed file."""
    if file.state in (F.FAILED, F.SUPERSEDED):
        prechecks.refuse("file_not_current")
    pair = mac_rotation_of(file)
    moved = pair is not None and pair.state in (MacRotation.State.CONFIRMED,)  # (a state, not a secret)
    if moved:
        pair = None  # the move is done: its file is an ordinary file for the client's other servers
    # guard: unscoped-ok: the client's newest file version, for the delivery pre-check
    newest = FeatureFile.objects.filter(client_id=file.client_id).order_by("-version").values_list("pk", flat=True)
    if moved or file.state == F.CONFIRMED:
        # a failed newer file runs nowhere: the one the client has still goes on
        newest = newest.exclude(state=F.FAILED)
    if returned:
        newest = newest.filter(state=F.CONFIRMED)
    if pair is None and on_mac_key(file.client_id):
        # a partly moved client: a move under way for its Mac-key servers is not "newer" for the others' files
        newest = newest.exclude(request__mac_rotation__state__in=MacRotation.OPEN)
    # a rotation under way waits for the servers on the Mac key only: a renewal of the others may be newer than it
    if newest.first() != file.pk and (pair is None or pair.state not in MacRotation.OPEN):
        prechecks.refuse("file_not_current")
    if file.expires_at <= timezone.now():
        prechecks.refuse("file_expired")  # the server's verifier would refuse it; a renewal signs a new one
    # guard: unscoped-ok: whether the file is a rotation's paired file (never delivered here)
    if RotationFile.objects.filter(paired_file_id=file.pk).exists():
        prechecks.refuse("rotation_pair_not_deliverable")
    if pair is None and rotation is None:
        return
    if pair is None or rotation is None or pair.pk != rotation.pk:
        prechecks.refuse("rotation_pair_needs_rotate")
    if pair.state not in (MacRotation.State.SIGNED, MacRotation.State.DELIVERED):
        prechecks.refuse("rotation_not_deliverable")
    if pair.expires_at <= timezone.now():
        prechecks.refuse("rotation_expired")  # the server would refuse it as expired


def check_delivery(client: Client, server: Server, *, delivery: FeatureDelivery | None = None) -> None:
    """The pre-checks of one delivery (the module's docstring), with the deploy engine's stable codes. A
    ``first_deploy`` delivery is its deployment's own: that deployment is not busy for it, and its server's release is
    the one that deployment just deployed."""
    if client.status == Client.Status.ARCHIVED:
        prechecks.refuse("client_archived")
    prechecks.check_channel(client, server)
    linked = delivery.deployment_id if delivery is not None and delivery.trigger == T.FIRST_DEPLOY else None
    if linked is None and not prechecks.known_version(server):
        prechecks.refuse("server_has_no_release")
    # guard: unscoped-ok: the server's active deployments, for the one-job-per-server rule
    deployments = Deployment.objects.filter(server=server, state__in=Deployment.ACTIVE)
    if (deployments.exclude(pk=linked) if linked is not None else deployments).exists():
        prechecks.refuse("server_busy")
    # guard: unscoped-ok: the server's active deliveries, for the same rule
    active = FeatureDelivery.objects.filter(server=server, state__in=FeatureDelivery.ACTIVE)
    if (active.exclude(pk=delivery.pk) if delivery is not None else active).exists():
        prechecks.refuse("server_busy")
    if prechecks.endpoints_busy(server):  # GAP 15: a panel-endpoints job of the server
        prechecks.refuse("server_busy")


def _confirmed_on(file: FeatureFile) -> set:
    # guard: unscoped-ok: the servers that confirmed this file (a system read)
    rows = FeatureDelivery.objects.filter(file=file, state=D.CONFIRMED).values_list("server_id", flat=True)
    return set(rows)


# --- events (the ssh-worker writes rows; the default worker records them) --------------------------------------------


def _details(row: FeatureDelivery, file: FeatureFile, **extra) -> dict:
    rotation = {"rotation_id": str(row.mac_rotation_id)} if row.mac_rotation_id else {}
    return {
        "delivery_id": str(row.pk),
        "file_id": str(file.pk),
        "server_id": str(row.server_id),
        "version": file.version,
        **rotation,
        **extra,
    }


def _event(row, action: str, details: dict, *, outcome=audit.SUCCESS, alert=None) -> None:
    kind, severity, text, dedupe = alert or ("", "", "", "")
    DeliveryEvent.objects.create(  # guard: unscoped-ok: the delivery's own outbox row (a system write)
        action=action,
        delivery=row,
        outcome=outcome,
        details=audit.clean_details(action, details, outcome),
        alert_kind=kind,
        alert_severity=severity,
        alert_text=text[:500],
        alert_dedupe=dedupe,
    )
    transaction.on_commit(_send_chain)


def _send_chain() -> None:
    from . import tasks

    try:
        tasks.features_chain.delay()
    except Exception:  # beat chains it within a minute
        logger.warning("could not queue the delivery chain; beat will chain the delivery events")


def _send(delivery_id) -> None:
    """Sends the ssh-worker's task by name (deployments never imports remote). The id only."""
    from celery import current_app

    try:
        current_app.send_task(SSH_INSTALL, args=[str(delivery_id)])
    except Exception:  # the broker is down: the tick fails the delivery after QUEUE_LIMIT; nothing ran
        logger.warning("could not queue %s for delivery %s", SSH_INSTALL, delivery_id)


def delivery_dedupe(kind: str, server_id, file_id) -> str:
    return f"{kind}:server:{server_id}:file:{file_id}"


def renewal_dedupe(client_id, cause: str) -> str:
    return f"{RENEWAL_ALERT if cause != 'expired' else EXPIRED_ALERT}:client:{client_id}:{cause}"


# --- a person's delivery (web) ---------------------------------------------------------------------------------------


def _audited(function):
    """A refusal (``CheckRefused`` included) is recorded as a refused ``features.delivery_requested``."""
    signature = inspect.signature(function)

    @functools.wraps(function)
    def wrapper(*args, **kwargs):
        try:
            return function(*args, **kwargs)
        except Exception as exc:
            code = audit.security_refusal(exc) or (exc.code if isinstance(exc, CheckRefused | Forbidden) else None)
            if code is not None and not (connection.in_atomic_block and connection.needs_rollback):
                bound = signature.bind_partial(*args, **kwargs).arguments
                file = bound.get("file")
                audit.record(
                    "features.delivery_requested",
                    actor=bound.get("actor"),
                    target_type="client",
                    target_id=getattr(file, "client_id", None),
                    outcome=audit.REFUSED,
                    request=bound.get("request"),
                    details={"file_id": str(getattr(file, "pk", "")), "trigger": T.MANUAL, "refusal": code},
                )
            raise

    return wrapper


def _lock_client(pk) -> Client:
    # guard: unscoped-ok: the file's client, locked (the lock order: first, after the actor)
    client = Client.objects.select_for_update(no_key=True, of=("self",)).filter(pk=pk).first()
    if client is None:
        raise Conflict("The client no longer exists.", "not_found")
    return client


def lock_file(pk) -> FeatureFile:
    """``_lock_file`` for the deploy engine's first gated deploy (``services.record_run``)."""
    return _lock_file(pk)


def _lock_file(pk) -> FeatureFile:
    # guard: unscoped-ok: the file named by the view (found through for_user), locked (after the client)
    query = FeatureFile.objects.select_for_update(no_key=True, of=("self",)).select_related("request")
    file = query.filter(pk=pk).first()
    if file is None:
        raise Conflict("The file no longer exists.", "not_found")
    return file


def _create(file: FeatureFile, server: Server, trigger: str, *, actor=None, session=None, **fields) -> FeatureDelivery:
    """One delivery row. A Mac rotation's paired file is always sent with its rotation (GAP 7): the row names it."""
    return FeatureDelivery.objects.create(  # guard: unscoped-ok: system write under the client and file locks
        file=file,
        client_id=file.client_id,
        server=server,
        trigger=trigger,
        requested_by=actor,
        requester_session=session,
        mac_rotation=open_rotation_of(file),
        **fields,
    )


def _record_requested(row: FeatureDelivery, file: FeatureFile, *, actor=None, request=None, refusal: str = "") -> None:
    details = {"delivery_id": str(row.pk), "file_id": str(file.pk), "server_id": str(row.server_id),
               "version": file.version, "trigger": row.trigger}  # fmt: skip
    if row.mac_rotation_id:
        details["rotation_id"] = str(row.mac_rotation_id)
    if refusal:
        details["refusal"] = refusal
    audit.record(
        "features.delivery_requested",
        actor=actor if actor is not None else audit.SYSTEM,
        target_type="client",
        target_id=file.client_id,
        outcome=audit.REFUSED if refusal else audit.SUCCESS,
        request=request,
        details=details,
    )


@_audited
def request(actor, file: FeatureFile, *, request=None) -> list[FeatureDelivery]:
    """A person delivers the client's newest signed file to every server of the client in service that has not
    confirmed it, one delivery per server, all or nothing: every pre-check passes for every server first."""
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        if SIGN not in permissions:
            raise Forbidden(f"You need the {SIGN} permission.", "permission_denied")
        if not any(k in permissions for k in CLIENT_READERS) or not any(k in permissions for k in SERVER_READERS):
            raise Forbidden("You need to be able to see clients and servers to deliver.", "reader_required")
        client = _lock_client(file.client_id)
        file = _lock_file(file.pk)
        pair = open_rotation_of(file)
        if pair is not None and not rbac.is_owner(actor):
            # GAP 7 (owner answer Q1): sending a Mac rotation is an Owner's act
            raise Forbidden("Only an Owner can send the move to the panel's key.", "owner_required")
        check_file(file, rotation=pair)
        _check_mode(file, client)
        servers = list(targets(file).select_for_update(no_key=True).order_by("pk"))
        if not servers:
            prechecks.refuse("no_server")
        # one that was another client's since it confirmed this file has to take it again
        moved = {pk for pk, last in last_confirmed([s.pk for s in servers]).items() if last[0] != client.pk}
        done = _confirmed_on(file) - moved
        servers = [server for server in servers if server.pk not in done]
        if not servers:
            prechecks.refuse("nothing_to_deliver")
        for server in servers:
            check_delivery(client, server)
        rbac.require_session(actor, request)
        session = getattr(request, "staff_session", None)
        accounts.require_step_up(session, PURPOSE)
        try:
            with transaction.atomic():
                rows = [_create(file, server, T.MANUAL, actor=actor, session=session) for server in servers]
        except IntegrityError:
            prechecks.refuse("server_busy")  # a concurrent delivery won the unique index
        for row in rows:
            _record_requested(row, file, actor=actor, request=request)
        transaction.on_commit(lambda: [_send(row.pk) for row in rows])
    return rows


# --- the ssh-worker's side (no audit, no alert: DeliveryEvent rows) ---------------------------------------------------


@dataclass(frozen=True)
class Claim:
    delivery_id: object
    server_id: object
    file_id: object
    rotation_id: object = None  # GAP 7: send with ``features rotate``, this rotation first


def _lock(pk) -> FeatureDelivery | None:
    # guard: unscoped-ok: the delivery named by the task or the tick, locked (after its client and file)
    query = FeatureDelivery.objects.select_for_update(no_key=True, of=("self",)).select_related("server")
    return query.filter(pk=pk).first()


def _lock_chain(delivery_id) -> tuple[Client, FeatureFile, FeatureDelivery] | None:
    """The lock order from a delivery id: its client, then its file, then the delivery. The two ids are read unlocked
    first; a delivery's client and file never change."""
    # guard: unscoped-ok: the client and file of the delivery the task or the tick names, to lock them first
    ids = FeatureDelivery.objects.filter(pk=delivery_id).values_list("client_id", "file_id").first()
    if ids is None:
        return None
    client = _lock_client(ids[0])
    file = _lock_file(ids[1])
    row = _lock(delivery_id)
    return None if row is None else (client, file, row)


def _requester_refusal(row: FeatureDelivery) -> str:
    user = StaffUser.objects.filter(pk=row.requested_by_id).first()  # guard: unscoped-ok: re-read the requester
    if user is None or not user.is_active or user.activated_at is None:
        return "requester_inactive"
    if not user.has_totp:
        return "requester_not_enrolled"
    if SIGN not in rbac.effective_permissions(user):
        return "permission_denied"
    if not accounts.session_is_live(row.requester_session_id, user.pk):
        return "requester_session_ended"
    return ""


def claim(delivery_id) -> Claim | None:
    """The ssh-worker's re-validation (ARCHITECTURE.md §3), then ``running``. A refusal ends the delivery with nothing
    sent (``refused``)."""
    with transaction.atomic():
        locked = _lock_chain(delivery_id)
        if locked is None:
            return None
        client, file, row = locked
        if row.state != D.QUEUED:
            return None  # cancelled by the tick, or a redelivered task: nothing to do
        refusal = _requester_refusal(row) if row.trigger == T.MANUAL else ""
        if not refusal:
            try:
                returned = row.trigger == T.SUSPENSION_RETRY and file.state == F.CONFIRMED
                check_file(file, rotation=_rotation_row(row), returned=returned)
                if returned or row.trigger == T.MANUAL:
                    _check_mode(file, client)  # a suspend or un-suspend may have been asked for meanwhile
                check_delivery(client, row.server, delivery=row)
            except CheckRefused as exc:
                refusal = exc.code
        if refusal:
            _finish(row, file, Mapped(D.REFUSED, refusal, Severity.WARNING), outcome=None)
            return None
        row.state, row.started_at = D.RUNNING, timezone.now()
        row.save(update_fields=["state", "started_at", "updated_at"])
        return Claim(row.pk, row.server_id, row.file_id, row.mac_rotation_id)


def _rotation_row(row: FeatureDelivery) -> MacRotation | None:
    if not row.mac_rotation_id:
        return None
    # guard: unscoped-ok: the rotation the delivery names (a system read, under the client and file locks)
    return MacRotation.objects.filter(pk=row.mac_rotation_id).first()


def record(delivery_id, outcome, *, refusal: str = "") -> None:
    """The delivery's result. ``refusal``: refused by ``remote`` before anything ran (the channel, the server's state);
    ``outcome`` None without a refusal: the worker failed during the call (``unknown``)."""
    with transaction.atomic():
        locked = _lock_chain(delivery_id)
        if locked is None:
            return
        _, file, row = locked
        if row.state != D.RUNNING:
            return
        if refusal:
            mapped = Mapped(D.REFUSED, refusal[:48], Severity.WARNING)
        elif outcome is None:
            mapped = Mapped(D.UNKNOWN, "worker_error", Severity.CRITICAL)
        elif row.mac_rotation_id:
            rotation = _rotation_row(row)
            parsed = parse_rotate_result(outcome.lines)
            mapped = map_rotate(
                outcome.exit_status, outcome.lost, parsed, version=file.version, sha256=file.sha256,
                rotation_sha256=rotation.sha256, new_fingerprint=rotation.new_fingerprint,
            )  # fmt: skip
            if parsed is not None:
                row.reported_status = parsed.status
                row.reported_version = parsed.version
                row.reported_sha256 = parsed.paired_sha256
                row.reported_fingerprint = parsed.new_fingerprint
        else:
            parsed = parse_result(outcome.lines)
            mapped = map_install(outcome.exit_status, outcome.lost, parsed, version=file.version, sha256=file.sha256)
            if parsed is not None:
                row.reported_status = parsed.status
                row.reported_version = parsed.version
                row.reported_sha256 = parsed.sha256
        _finish(row, file, mapped, outcome=outcome)


def _finish(row: FeatureDelivery, file: FeatureFile, mapped: Mapped, *, outcome) -> None:
    """Ends a delivery (under the client and file locks): its state, the file's state, and the events."""
    now = timezone.now()
    row.state, row.result, row.installer_reason = mapped.state, mapped.result, mapped.reason
    row.exit_status = getattr(outcome, "exit_status", None)
    row.lost = bool(getattr(outcome, "lost", False))
    row.finished_at = now
    if mapped.state == D.CONFIRMED:
        row.confirmed_via = "installer"
    row.save()
    # the installer saw the file, or may have: anything but a refusal before it ran, the 126 and a task never started
    reached = mapped.result not in (*NOT_SENT, "never_started") and (
        mapped.state in (D.CONFIRMED, D.FAILED, D.UNKNOWN) or mapped.result == INSTALLER_REFUSED
    )
    if reached and file.state == F.SIGNED:
        file.state = F.DELIVERED
        file.save(update_fields=["state", "updated_at"])
    if reached and row.mac_rotation_id:
        _rotation_reached(row.mac_rotation_id)
    if mapped.state != D.CONFIRMED:
        _fail_if_on_no_server(file)
        if row.mac_rotation_id and file.state == F.FAILED:
            _rotation_failed(row, file, cause="refused")
    alert = None
    if mapped.state != D.CONFIRMED:
        kind = MISMATCH_ALERT if mapped.result == "mismatch" else DELIVERY_ALERT
        alert = (kind, mapped.severity or Severity.WARNING, _alert_text(row, file, mapped),
                 delivery_dedupe(kind, row.server_id, file.pk))  # fmt: skip
    _event(
        row,
        "features.file_delivered",
        _details(row, file, sha256=file.sha256, trigger=row.trigger, state=row.state, result=row.result,
                 installer_reason=row.installer_reason, reported_status=row.reported_status,
                 reported_version=row.reported_version, exit_status=row.exit_status, lost=row.lost,
                 **({"reported_fingerprint": row.reported_fingerprint} if row.mac_rotation_id else {})),
        outcome=audit.REFUSED if mapped.state == D.REFUSED else audit.SUCCESS,
        alert=alert if mapped.result != "mismatch" else None,
    )  # fmt: skip
    if mapped.result == "mismatch":
        _event(
            row,
            "features.file_mismatch",
            _details(row, file, sha256=file.sha256, reported_version=row.reported_version,
                     reported_sha256=row.reported_sha256),
            outcome=audit.REFUSED,
            alert=alert,
        )  # fmt: skip
    if mapped.state == D.CONFIRMED:
        _confirm(row, file, via="installer")
    elif row.trigger in (T.RENEWAL, T.RENEWAL_RETRY):
        _event(row, "features.renewal_failed", _details(row, file, result=row.result), outcome=audit.REFUSED)
    if row.trigger == T.FIRST_DEPLOY:
        _first_gated_finished(row.deployment_id, file, delivery=row, state=row.state, result=row.result)


def _may_hold(file: FeatureFile, server_id) -> bool:
    """Whether ``server_id`` holds ``file``, may hold it, or has not answered for it yet: its newest delivery of the
    file that reached a verdict decides. Confirmed, queued, running, unknown or mismatched: it holds it or may. An
    installer refusal or the 126 (no installer at all): it does not. A delivery where nothing ran (a pre-check or
    channel refusal, never started) says nothing, and the one before it decides; when every one was such, the file
    never reached the server. A server with no delivery of the file at all has not answered yet."""
    # guard: unscoped-ok: the deliveries of this file to this server (a system read, under the client and file locks)
    rows = list(FeatureDelivery.objects.filter(file=file, server_id=server_id).order_by("-created_at")
                .values_list("state", "result"))  # fmt: skip
    if not rows:
        return True
    for state, result in rows:
        if state in (D.CONFIRMED, D.UNKNOWN, *FeatureDelivery.ACTIVE) or result in ("mismatch",):
            return True
        if result in (INSTALLER_REFUSED, *NOT_SENT):
            return False
    return False


def _fail_if_on_no_server(file: FeatureFile) -> None:
    """``failed`` once an installer refused the file and every server of the client in service has a final answer
    that it does not hold it (``_may_hold``): one refusal never fails a file another server may still install, may have
    installed, or has not answered for yet."""
    if file.state not in (F.SIGNED, F.DELIVERED):
        return
    # guard: unscoped-ok: whether an installer refused this file (a system read)
    if not FeatureDelivery.objects.filter(file=file, result=INSTALLER_REFUSED).exists():
        return
    if any(_may_hold(file, pk) for pk in targets(file).values_list("pk", flat=True)):
        return
    file.state = F.FAILED  # no server holds these bytes: the client is free for its next file
    file.save(update_fields=["state", "updated_at"])


def _alert_text(row: FeatureDelivery, file: FeatureFile, mapped: Mapped) -> str:
    where = f"server {row.server.label}"
    if row.mac_rotation_id:
        return _rotation_alert_text(where, file, mapped)
    if mapped.result == CANNOT_RECEIVE:
        return f"Features file version {file.version} not delivered to {where}. {CANNOT_RECEIVE_TEXT}."
    if mapped.result == "mismatch":
        return (
            f"Features file version {file.version} on {where}: the installer reported another file (version "
            f"{row.reported_version}). Not confirmed; check the server."
        )
    if mapped.result == INSTALLER_REFUSED:
        return f"Features file version {file.version}: the installer on {where} refused it ({mapped.reason})."
    if mapped.state == D.UNKNOWN:
        return (
            f"Features file version {file.version} to {where}: the result is unknown ({mapped.result}). It is not "
            "retried automatically, except by the renewal's hourly retry."
        )
    return f"Features file version {file.version} not delivered to {where} ({mapped.result})."


def _rotation_alert_text(where: str, file: FeatureFile, mapped: Mapped) -> str:
    """GAP 7: the server still trusts the Mac key and runs its Mac-signed file; nothing went OFF."""
    head = f"Move to the panel's key (features version {file.version}) not confirmed on {where}"
    if mapped.result == CANNOT_ROTATE:
        return f"{head}. {CANNOT_ROTATE_TEXT}."
    if mapped.result == "mismatch":
        return f"{head}: the installer reported another rotation, file or key. Check the server."
    if mapped.result == INSTALLER_REFUSED:
        return f"{head}: the installer refused it ({mapped.reason}). The server keeps the Mac key."
    if mapped.state == D.UNKNOWN:
        return f"{head}: the result is unknown ({mapped.result}). An Owner may send it again: it is a no-op if done."
    return f"{head} ({mapped.result})."


def _lock_rotation(rotation_id) -> MacRotation | None:
    # guard: unscoped-ok: the rotation a delivery names, locked after its client and file
    return MacRotation.objects.select_for_update(no_key=True, of=("self",)).filter(pk=rotation_id).first()


def _rotation_reached(rotation_id) -> None:
    rotation = _lock_rotation(rotation_id)
    if rotation is not None and rotation.state in (MacRotation.State.SIGNED,):  # (a state, not a secret)
        rotation.state = MacRotation.State.DELIVERED
        rotation.save(update_fields=["state", "updated_at"])


def _rotation_failed(row: FeatureDelivery, file: FeatureFile, *, cause: str) -> None:
    """The rotation's paired file failed everywhere (or the rotation expired): ``failed``, audited, with the alert. The
    servers that did not confirm it still trust the Mac key and run their Mac-signed file."""
    rotation = _lock_rotation(row.mac_rotation_id)
    if rotation is None or rotation.state not in MacRotation.OPEN:
        return
    rotation.state = MacRotation.State.FAILED
    rotation.save(update_fields=["state", "updated_at"])
    audit.record(
        "features.mac_rotation_failed",
        actor=audit.SYSTEM,
        target_type="client",
        target_id=file.client_id,
        outcome=audit.REFUSED,
        details={"rotation_id": str(rotation.pk), "file_id": str(file.pk), "cause": cause},
    )


def _confirm(row: FeatureDelivery, file: FeatureFile, *, via: str) -> None:
    """A server confirmed the file. The file is ``confirmed`` once every server it goes to has (``targets``); then
    the client's older files are ``superseded``, except a Mac rotation's file still under way (it waits for the servers
    on the Mac key, which run their own file). GAP 7: a Mac rotation is confirmed once every server it goes to
    confirmed it; its file is then an ordinary file for the client's other servers: delivered to them when it is the
    client's newest file, else ``confirmed`` at once (those servers run a newer one) without touching what they run."""
    row.state, row.confirmed_via = D.CONFIRMED, via
    row.save(update_fields=["state", "confirmed_via", "updated_at"])
    moved = None
    if row.mac_rotation_id:
        servers = set(targets(file).values_list("pk", flat=True))
        rotation = _lock_rotation(row.mac_rotation_id)
        if servers <= _confirmed_on(file) and rotation is not None and rotation.state in MacRotation.OPEN:
            # every server it goes to runs the paired file, so each one trusts the panel's key
            rotation.state, rotation.confirmed_at = MacRotation.State.CONFIRMED, timezone.now()
            rotation.save(update_fields=["state", "confirmed_at", "updated_at"])
            moved = (rotation, len(servers))
    whole = set(targets(file).values_list("pk", flat=True)) <= _confirmed_on(file)
    # guard: unscoped-ok: whether the client has a newer file (a system read, under the client's lock)
    newer = FeatureFile.objects.filter(
        client_id=file.client_id, version__gt=file.version, state__in=(F.CONFIRMED, F.DELIVERED)
    ).exists()  # a failed (or never sent) newer file runs nowhere: the move's file still goes to the others
    if (whole or (moved and newer)) and file.state != F.CONFIRMED:
        file.state = F.CONFIRMED
        file.save(update_fields=["state", "updated_at"])
        # guard: unscoped-ok: the client's older files, settled under the client's lock
        older = FeatureFile.objects.filter(client_id=file.client_id, version__lt=file.version)
        older = older.exclude(request__mac_rotation__state__in=MacRotation.OPEN)
        older.filter(state__in=(F.CONFIRMED, F.SIGNED, F.DELIVERED)).update(
            state=F.SUPERSEDED, updated_at=timezone.now()
        )
    elif not whole and file.state == F.SIGNED:
        file.state = F.DELIVERED
        file.save(update_fields=["state", "updated_at"])
    _event(row, "features.file_confirmed", _details(row, file, via=via, file_state=file.state))
    if moved:
        rotation, count = moved
        _event(row, "features.mac_rotation_confirmed", {
            "rotation_id": str(rotation.pk), "file_id": str(file.pk), "new_fingerprint": rotation.new_fingerprint,
            "servers": count,
        })  # fmt: skip
    if whole and file.request.kind in (SigningRequest.Kind.RENEWAL,):
        _event(row, "features.file_renewed", _details(row, file, expires_at=file.expires_at.isoformat()))


# --- the first gated deploy's install (GAP 11b; the ssh-worker, in the deployment's job) ----------------------------


def _first_gated_finished(deployment_id, file: FeatureFile, *, delivery: FeatureDelivery | None, state: str,
                          result: str) -> None:  # fmt: skip
    """The deployment's ``deployment.first_gated_finished`` outbox row (``DeployEvent``, chained by
    ``services.chain_events``): ids, the version, the sha256, the delivery's state and result, the file's state; never
    the file's bytes or its signature. Anything but a confirmation carries the critical alert."""
    # guard: unscoped-ok: the deployment the delivery installs the file of (a system read)
    deployment = Deployment.objects.select_related("release", "server", "client").get(pk=deployment_id)
    confirmed = state == D.CONFIRMED
    action = "deployment.first_gated_finished"
    details = {
        "job_id": str(deployment.job_id), "server_id": str(deployment.server_id), "tag": deployment.release.tag,
        "file_id": str(file.pk), "version": file.version, "sha256": file.sha256,
        "delivery_id": str(delivery.pk) if delivery is not None else None, "state": state, "result": result,
        "file_state": file.state,
    }  # fmt: skip
    alert = ("", "", "")
    if not confirmed and result != "not_deployed":
        alert = (
            FIRST_GATED_ALERT,
            Severity.CRITICAL,
            f"Release {deployment.release.tag} was deployed to server {deployment.server.label} "
            f"({deployment.client.name}), but its features file version {file.version} was not installed ({result}): "
            "gated modules are OFF. Deliver the file again from the client's features file page.",
        )
    DeployEvent.objects.create(  # guard: unscoped-ok: the ssh-worker's own outbox row (a system write)
        action=action,
        deployment=deployment,
        outcome=audit.SUCCESS if confirmed else audit.REFUSED,
        details=audit.clean_details(action, details, audit.SUCCESS if confirmed else audit.REFUSED),
        alert_kind=alert[0],
        alert_severity=alert[1],
        alert_text=alert[2][:500],
    )
    transaction.on_commit(_send_deploy_chain)


def _send_deploy_chain() -> None:
    from . import tasks

    try:
        tasks.chain_events.delay()
    except Exception:  # beat chains it within a minute
        logger.warning("could not queue chain_events; beat will chain the deploy events")


def create_first_deploy(deployment: Deployment, file: FeatureFile, server: Server) -> FeatureDelivery | None:
    """In ``services.record_run``'s transaction, when ``deployment`` (a first gated deploy) ended: with the result
    ``deployed``, its one ``first_deploy`` delivery of ``file``, ``queued``, for the ssh-worker to claim at once in the
    same job. Called with the client, the file, the server and the deployment locked, in that order. None when it
    exists already or the deployment did not deploy (``deployment.first_gated_finished`` says so, once)."""
    # guard: unscoped-ok: whether this deployment's delivery exists already (a system read)
    if FeatureDelivery.objects.filter(deployment=deployment).exists():
        return None
    if deployment.result not in ("deployed",):  # the result, not the state: the verify tick may have moved it on
        # guard: unscoped-ok: whether the not-started end was recorded already (a system read)
        done = DeployEvent.objects.filter(deployment=deployment, action=DeployEvent.Action.FIRST_GATED_FINISHED)
        if not done.exists():
            _first_gated_finished(deployment.pk, file, delivery=None, state="not_started", result="not_deployed")
        return None
    try:
        with transaction.atomic():
            return _create(file, server, T.FIRST_DEPLOY, actor=deployment.job.requested_by, deployment=deployment)
    except IntegrityError:  # another delivery holds the server: nothing ran; recorded, with the critical alert
        _first_gated_finished(deployment.pk, file, delivery=None, state=D.REFUSED, result="server_busy")
        return None


def abandon_first_deploy(deployment_id) -> None:
    """The ssh-worker could not start or finish the install of ``deployment_id``'s file in its job (an error, not a
    result): its queued delivery is failed now (``never_started``, nothing ran), a running one is ``unknown``
    (``worker_error``, never assumed); either records ``deployment.first_gated_finished`` with the critical alert. No
    delivery at all: the deployment's own end (``_first_gated_orphan``)."""
    # guard: unscoped-ok: the delivery linked to the deployment the task names (a system read)
    pk = FeatureDelivery.objects.filter(deployment_id=deployment_id).values_list("pk", flat=True).first()
    if pk is None:
        _first_gated_orphan(deployment_id)
        return
    with transaction.atomic():
        locked = _lock_chain(pk)
        if locked is None or locked[2].state not in FeatureDelivery.ACTIVE:
            return  # it ended already (its own result was recorded)
        _, file, row = locked
        if row.state == D.RUNNING:
            _finish(row, file, Mapped(D.UNKNOWN, "worker_error", Severity.CRITICAL), outcome=None)
        else:
            _finish(row, file, Mapped(D.FAILED, "never_started", Severity.WARNING), outcome=None)


def _first_gated_orphan(deployment_id) -> None:
    """A first gated deploy that ended ``deployed`` with no delivery and no ``deployment.first_gated_finished``: it is
    recorded ``not_started``, with the critical alert. Under the client, the file and the deployment locks."""
    # guard: unscoped-ok: the ids of the deployment (they never change), to lock in order
    ids = Deployment.objects.filter(pk=deployment_id).values_list("client_id", "first_gated_file_id").first()
    if ids is None or ids[1] is None:
        return
    with transaction.atomic():
        _lock_client(ids[0])
        file = _lock_file(ids[1])
        # guard: unscoped-ok: the deployment, locked after its client and file
        row = Deployment.objects.select_for_update(no_key=True).filter(pk=deployment_id).first()
        if row is None or row.result not in ("deployed",):
            return
        # guard: unscoped-ok: whether its delivery or its end exists (a system read)
        if FeatureDelivery.objects.filter(deployment=row).exists() or DeployEvent.objects.filter(
            deployment=row, action=DeployEvent.Action.FIRST_GATED_FINISHED
        ).exists():  # fmt: skip
            return
        _first_gated_finished(row.pk, file, delivery=None, state="not_started", result="not_started")


def _first_gated_orphans(now) -> None:
    """The tick's safety net (GAP 11b): a first gated deploy that ended ``deployed`` more than ``ORPHAN_AFTER`` ago
    with no linked delivery and no recorded end. ``record_run`` queues the delivery in the run's own transaction, so
    this finds only what nothing else can."""
    # guard: unscoped-ok: system sweep over first gated deploys that deployed
    due = Deployment.objects.filter(
        first_gated_file__isnull=False, result="deployed", finished_at__lt=now - ORPHAN_AFTER
    )
    # guard: unscoped-ok: system sweep: the deployments that have their delivery
    linked = FeatureDelivery.objects.filter(deployment__isnull=False).values("deployment_id")
    # guard: unscoped-ok: system sweep: the deployments whose end is recorded
    ended = DeployEvent.objects.filter(action=DeployEvent.Action.FIRST_GATED_FINISHED).values("deployment_id")
    due = due.exclude(pk__in=linked).exclude(pk__in=ended)
    for pk in list(due.values_list("pk", flat=True)[:200]):
        _first_gated_orphan(pk)


# --- the default worker: chain the events, settle, deliver automatically, alert -------------------------------------


def _record_event(row: DeliveryEvent, client_id) -> None:
    """One audit event per outbox row, the action written out (the audit call-site scan reads literal names)."""
    common = {"actor": audit.SYSTEM, "target_type": "client", "target_id": client_id, "outcome": row.outcome,
              "details": row.details}  # fmt: skip
    if row.action in (DeliveryEvent.Action.DELIVERED,):
        audit.record("features.file_delivered", **common)
    elif row.action in (DeliveryEvent.Action.CONFIRMED,):
        audit.record("features.file_confirmed", **common)
    elif row.action in (DeliveryEvent.Action.MISMATCH,):
        audit.record("features.file_mismatch", **common)
    elif row.action in (DeliveryEvent.Action.RENEWED,):
        audit.record("features.file_renewed", **common)
    elif row.action in (DeliveryEvent.Action.RENEWAL_FAILED,):
        audit.record("features.renewal_failed", **common)
    elif row.action in (DeliveryEvent.Action.MAC_ROTATION_CONFIRMED,):
        audit.record("features.mac_rotation_confirmed", **common)
    else:
        raise ValueError(f"unknown delivery event {row.action!r}")


def _resolve_server(client_id, server_id, file_id, via: str) -> None:
    """A confirmation of ``file_id`` on a server resolves that server's delivery alerts for this file and the client's
    older files, never a newer file's. The mismatch alert of this file is resolved only by the installer's own
    confirmation (its version AND sha256): a server's report carries no sha256, so it never proves which bytes are
    installed, and it resolves no mismatch alert."""
    # guard: unscoped-ok: the confirmed file's version (a system read)
    version = FeatureFile.objects.filter(pk=file_id).values_list("version", flat=True).first()
    if version is None:
        return
    # guard: unscoped-ok: the client's files up to this one that were sent to this server (a system read)
    sent = FeatureDelivery.objects.filter(client_id=client_id, server_id=server_id, file__version__lte=version)
    for sent_id in set(sent.values_list("file_id", flat=True)):
        alerts.resolve_alert(delivery_dedupe(DELIVERY_ALERT, server_id, sent_id))
    if via in ("installer",):
        alerts.resolve_alert(delivery_dedupe(MISMATCH_ALERT, server_id, file_id))


def _resolve_renewal(client_id) -> None:
    for cause in RENEWAL_CAUSES:
        alerts.resolve_alert(renewal_dedupe(client_id, cause))


def chain_events(limit: int = 500) -> int:
    # guard: unscoped-ok: system sweep over the pending delivery events
    ids = list(DeliveryEvent.objects.filter(chained_at__isnull=True).values_list("pk", flat=True)[:limit])
    done = 0
    for pk in ids:
        try:
            with transaction.atomic(), audit.batch():
                # guard: unscoped-ok: one pending outbox row, locked; another worker chaining it skips it
                row = DeliveryEvent.objects.select_for_update(skip_locked=True).filter(pk=pk, chained_at=None).first()
                if row is None:
                    continue
                fields = ("client_id", "server_id", "file_id", "confirmed_via")
                # guard: unscoped-ok: the event's delivery, for the alert's subject and the audit target
                delivery = FeatureDelivery.objects.filter(pk=row.delivery_id).values(*fields).first()
                if row.alert_kind:
                    alerts.open_alert(
                        row.alert_kind, row.alert_severity, subject_type=Subject.SERVER,
                        subject_id=delivery["server_id"], text=row.alert_text, dedupe=row.alert_dedupe or None,
                    )  # fmt: skip
                row.chained_at = timezone.now()
                row.save(update_fields=["chained_at", "updated_at"])
                _record_event(row, delivery["client_id"])
                if row.action in (DeliveryEvent.Action.CONFIRMED,):
                    _resolve_server(delivery["client_id"], delivery["server_id"], delivery["file_id"],
                                    delivery["confirmed_via"])  # fmt: skip
                    if row.details.get("file_state") in (F.CONFIRMED,):
                        _resolve_renewal(delivery["client_id"])
                done += 1
        except Exception:
            logger.exception("could not record delivery event %s; it stays pending", pk)
    return done


def _expire(now) -> None:
    """A running delivery with no result (the ssh-worker died) is ``unknown``; a queued one never claimed is
    ``failed`` (nothing ran: the claim checks the state, so a late task does nothing)."""
    late = Q(state=D.RUNNING, started_at__lt=now - RUN_LIMIT) | Q(state=D.QUEUED, created_at__lt=now - QUEUE_LIMIT)
    due = FeatureDelivery.objects.filter(late)  # guard: unscoped-ok: system sweep over deliveries that wait on time
    for pk in list(due.values_list("pk", flat=True)[:200]):
        with transaction.atomic():
            locked = _lock_chain(pk)
            if locked is None or locked[2].state not in FeatureDelivery.ACTIVE:
                continue
            _, file, row = locked
            if row.state == D.RUNNING:
                _finish(row, file, Mapped(D.UNKNOWN, "no_result_in_time", Severity.CRITICAL), outcome=None)
            else:
                _finish(row, file, Mapped(D.FAILED, "never_started", Severity.WARNING), outcome=None)


def _fail_expired(now) -> None:
    """A file still waiting for its confirmation that has expired can never be delivered (``file_expired``) nor
    confirmed: it is ``failed``, so the client is free for its next signing (the pending rule). Not while a delivery of
    it is queued or running; the next tick decides once that one ended."""
    # guard: unscoped-ok: system sweep over expired files still waiting for their confirmation
    due = FeatureFile.objects.filter(state__in=(F.SIGNED, F.DELIVERED), expires_at__lte=now)
    for pk, client_id in list(due.values_list("pk", "client_id")[:200]):
        with transaction.atomic():
            _lock_client(client_id)
            file = _lock_file(pk)
            if file.state not in (F.SIGNED, F.DELIVERED) or file.expires_at > now:
                continue
            # guard: unscoped-ok: whether a delivery of this file is still under way
            if FeatureDelivery.objects.filter(file=file, state__in=FeatureDelivery.ACTIVE).exists():
                continue
            file.state = F.FAILED
            file.save(update_fields=["state", "updated_at"])
            audit.record(
                "features.file_expired_unconfirmed",
                actor=audit.SYSTEM,
                target_type="client",
                target_id=client_id,
                details={"file_id": str(file.pk), "version": file.version, "expires_at": file.expires_at.isoformat()},
            )


def _fail_expired_rotations(now) -> None:
    """GAP 7: a Mac rotation past its ``expires_at`` that not every server confirmed can never be delivered again (the
    installer refuses it ``expired``): ``failed``, audited. Its paired file fails too when no server confirmed it. Not
    while a delivery of it is queued or running; the next tick decides once that one ended."""
    # guard: unscoped-ok: system sweep over Mac rotations past their expiry still waiting
    due = MacRotation.objects.filter(state__in=(MacRotation.State.SIGNED, MacRotation.State.DELIVERED),
                                     expires_at__lte=now)  # fmt: skip
    for pk, client_id, request_id in list(due.values_list("pk", "client_id", "request_id")[:200]):
        # guard: unscoped-ok: the paired file of the rotation (its id never changes)
        file_id = FeatureFile.objects.filter(request_id=request_id).values_list("pk", flat=True).first()
        if file_id is None:
            continue
        with transaction.atomic():
            _lock_client(client_id)
            file = _lock_file(file_id)
            # guard: unscoped-ok: whether a delivery of the rotation is still under way
            if FeatureDelivery.objects.filter(mac_rotation_id=pk, state__in=FeatureDelivery.ACTIVE).exists():
                continue
            rotation = _lock_rotation(pk)
            if rotation is None or rotation.state not in (MacRotation.State.SIGNED, MacRotation.State.DELIVERED):
                continue
            confirmed = _confirmed_on(file)
            if file.state in (F.SIGNED, F.DELIVERED) and not confirmed:
                file.state = F.FAILED
                file.save(update_fields=["state", "updated_at"])
            rotation.state = MacRotation.State.PARTIAL if confirmed else MacRotation.State.FAILED
            rotation.save(update_fields=["state", "updated_at"])
            if confirmed:
                _settle_partial(file)
            audit.record(
                "features.mac_rotation_failed",
                actor=audit.SYSTEM,
                target_type="client",
                target_id=client_id,
                outcome=audit.REFUSED,
                details={"rotation_id": str(pk), "file_id": str(file.pk), "cause": "expired",
                         "servers_confirmed": len(confirmed)},
            )  # fmt: skip


def _settle_partial(file: FeatureFile) -> None:
    """GAP 7: a Mac rotation expired after some servers confirmed its paired file (now ``partial``). Those servers
    trust the panel's key and run the file: it is ``confirmed`` for them (the client's older files ``superseded``), so
    it is renewed as usual and nothing goes OFF. The others keep the Mac key and their Mac-signed file; they are left
    out of every ordinary delivery (``on_mac_key``) until a new Mac rotation moves them. Never pending again."""
    if file.state not in (F.SIGNED, F.DELIVERED):
        return
    file.state = F.CONFIRMED
    file.save(update_fields=["state", "updated_at"])
    # guard: unscoped-ok: the client's older files, settled under the client's lock
    older = FeatureFile.objects.filter(client_id=file.client_id, version__lt=file.version)
    older = older.exclude(request__mac_rotation__state__in=MacRotation.OPEN)
    older.filter(state__in=(F.CONFIRMED, F.SIGNED, F.DELIVERED)).update(state=F.SUPERSEDED, updated_at=timezone.now())


def _mismatched(file: FeatureFile, server_id) -> bool:
    # guard: unscoped-ok: whether this server's installer ever reported another file for this one (a system read)
    return FeatureDelivery.objects.filter(file=file, server_id=server_id, result="mismatch").exists()


def _settle_from_reports(now) -> None:
    """Confirmation (2): a delivery that ended ``unknown`` is confirmed when its server reports that file's version as
    valid. The report carries no sha256, so it cannot prove which bytes are installed; it settles a lost result only:
    - of the client's newest deliverable file (``check_file``), never an older one a newer file waits to replace;
    - never on a server whose installer reported another version or sha256 for this file (a mismatch).
    ``suspended`` in the report is not used. It closes no mismatch alert (``_resolve_server``)."""
    # guard: unscoped-ok: system sweep over lost deliveries of files still waiting for their confirmation
    rows = FeatureDelivery.objects.filter(state=D.UNKNOWN, file__state__in=(F.SIGNED, F.DELIVERED))
    for pk, server_id in list(rows.values_list("pk", "server_id")[:200]):
        reported = reported_features(server_id)
        if reported is None or not reported.valid:
            continue
        with transaction.atomic():
            locked = _lock_chain(pk)
            if locked is None or locked[2].state != D.UNKNOWN:
                continue
            _, file, row = locked
            if reported.version not in (file.version,) or server_id in _confirmed_on(file):
                continue
            try:
                check_file(file)
            except CheckRefused:
                continue
            if not _mismatched(file, server_id):
                _confirm(row, file, via="report")


def _auto_files():
    """The files the tick delivers itself: the newest file of a client that is not archived, not confirmed, not
    failed or superseded, not a rotation's paired file, and either a renewal, a file signed after its hold, or an
    un-suspend's file (signed at once, with no hold: owner, 17 Dec)."""
    # guard: unscoped-ok: system sweep over files waiting for their delivery
    files = FeatureFile.objects.filter(state__in=(F.SIGNED, F.DELIVERED)).exclude(client__status=Client.Status.ARCHIVED)
    files = files.filter(rotation_file__isnull=True).select_related("request")
    renewal = files.filter(request__kind=SigningRequest.Kind.RENEWAL)
    held = files.filter(request__risky=True, request__hold_started_at__isnull=False)
    held = (held | files.filter(request__kind=SigningRequest.Kind.UNSUSPEND)).exclude(
        request__kind__in=(SigningRequest.Kind.RENEWAL, SigningRequest.Kind.ROTATION)
    )
    return list(renewal[:200]) + list(held[:200])


def _deliver_automatically(now) -> None:
    for candidate in _auto_files():
        try:
            with transaction.atomic(), audit.batch():
                client = _lock_client(candidate.client_id)
                file = _lock_file(candidate.pk)
                try:
                    check_file(file, rotation=open_rotation_of(file))
                except CheckRefused:
                    continue  # a newer file exists, or it failed meanwhile: nothing to deliver
                renewal = file.request.kind in (SigningRequest.Kind.RENEWAL,)
                done = _confirmed_on(file)
                for server in targets(file).select_for_update(no_key=True).order_by("pk"):
                    if server.pk in done:
                        continue
                    trigger = _due(file, server, renewal, now)
                    if trigger:
                        _start(client, file, server, trigger, now)
        except Exception:
            logger.exception("automatic delivery of file %s failed in the tick", candidate.pk)


SUSPENSION_KINDS = (SigningRequest.Kind.SUSPEND, SigningRequest.Kind.UNSUSPEND)
SUSPENDED_MODE = "suspended_mode"


def _due(file: FeatureFile, server: Server, renewal: bool, now) -> str:
    """The trigger of an automatic delivery of ``file`` to ``server`` now, or "": the first one for a renewal or a
    held file; then, for a renewal and for a suspend or un-suspend file (PR 3i, design/phase-3.md §4.4: the panel
    retries until the suspension is done), one every hour after the last ended unconfirmed."""
    # guard: unscoped-ok: the deliveries of this file to this server (a system read)
    last = FeatureDelivery.objects.filter(file=file, server=server).order_by("-created_at").first()
    if last is None:
        return T.RENEWAL if renewal else T.HOLD_RELEASE
    suspension = file.request.kind in SUSPENSION_KINDS
    if not (renewal or suspension) or last.state not in TERMINAL or last.state == D.CONFIRMED:
        return ""
    ended = last.finished_at or last.created_at
    if now - ended < RETRY_EVERY:
        return ""
    return T.RENEWAL_RETRY if renewal else T.SUSPENSION_RETRY


def last_confirmed(server_ids) -> dict:
    """What each server last confirmed, from **any** client (it may have been another's meanwhile): its id to
    ``(client id, file id, enabled)``. A server that confirmed no file is not in it."""
    # guard: unscoped-ok: the newest confirmed file of the servers named (a system read)
    rows = FeatureDelivery.objects.filter(server_id__in=server_ids, state=D.CONFIRMED)
    rows = rows.order_by("server_id", "-created_at").distinct("server_id")
    return {row[0]: row[1:] for row in rows.values_list("server_id", "file__client_id", "file_id", "file__enabled")}


def on_the_other_mode(client: Client) -> list[Server]:
    """The client's servers in service whose last confirmed file is this client's and has the other
    ``suspended_mode`` than its status asks for: one that was out of service (archived, or not the client's) while the
    others confirmed a suspend or un-suspend."""
    want = client.status == Client.Status.SUSPENDED
    servers = list(in_service(client.pk).order_by("label"))
    last = last_confirmed([server.pk for server in servers])
    return [
        server
        for server in servers
        if server.pk in last and last[server.pk][0] == client.pk and (SUSPENDED_MODE in last[server.pk][2]) != want
    ]


def without_a_file(client: Client) -> list[Server]:
    """The client's servers in service whose last confirmed file is not this client's, or that confirmed none: it may
    go on with another client's file, features on. The panel sends them nothing by itself (a person does). Without those
    still on the Mac key (``on_mac_key``: they have their own alert, and an ordinary file does not reach them)."""
    servers = list(in_service(client.pk).exclude(pk__in=on_mac_key(client.pk)).order_by("label"))
    last = last_confirmed([server.pk for server in servers])
    return [server for server in servers if server.pk not in last or last[server.pk][0] != client.pk]


def returned_file(client: Client) -> tuple[FeatureFile | None, str]:
    """The file a server ``on_the_other_mode`` is sent, and why none is ("" when one is): the client's newest confirmed
    file, whatever it was signed for (a renewal may have followed the suspend), while it has the status's mode. It is
    sent even when a newer ordinary change waits for a person or was refused by the other servers: that one may never
    come. A newer renewal, suspend or un-suspend goes to every server by itself (``_auto_files``), this one too."""
    # guard: unscoped-ok: the client's own files (a system read)
    files = FeatureFile.objects.filter(client=client).order_by("-version")
    confirmed = files.filter(state=F.CONFIRMED).first()
    if confirmed is None or not _fits_status(confirmed, client):
        return None, "suspension_not_done"  # the suspend or un-suspend itself: its own file goes to every server
    newer = files.filter(
        version__gt=confirmed.version, state__in=(F.SIGNED, F.DELIVERED), expires_at__gt=timezone.now()
    )
    if newer.filter(request__kind__in=(SigningRequest.Kind.RENEWAL, *SUSPENSION_KINDS)).exists():
        return None, "newer_file_on_its_way"
    try:
        check_file(confirmed, returned=True)
    except CheckRefused as exc:
        return None, exc.code
    return confirmed, ""


def installer_refusals(client: Client) -> dict[str, list[str]]:
    """Why the installer refused the client's newest confirmed file, on the servers whose last delivery of it ended
    so: the reason to their labels. Sending the same file again does not help for either reason kept here:
    ``older_version`` (the installer keeps one lowest version per server, also from another client's file) and
    ``wrong_client`` (the server's own ``CLIENT_SLUG`` names another client)."""
    # guard: unscoped-ok: the client's own files (a system read)
    file = FeatureFile.objects.filter(client=client, state=F.CONFIRMED).order_by("-version").first()
    # guard: unscoped-ok: the deliveries of that file (a system read)
    rows = FeatureDelivery.objects.filter(file=file, server__in=in_service(client.pk)) if file else []
    if file:
        rows = rows.order_by("server_id", "-created_at").distinct("server_id").select_related("server")
    found: dict[str, list[str]] = {}
    for row in rows:
        if row.state == D.REFUSED and row.installer_reason in ("older_version", "wrong_client"):
            found.setdefault(row.installer_reason, []).append(row.server.label)
    return {reason: sorted(labels) for reason, labels in found.items()}


def _fits_status(file: FeatureFile, client: Client) -> bool:
    return (SUSPENDED_MODE in file.enabled) == (client.status == Client.Status.SUSPENDED)


def _check_mode(file: FeatureFile, client: Client) -> None:
    """A person sends only a file with the mode of the client's status, whatever its state: during a suspend's hold,
    or after a suspend or un-suspend that failed, an older one would switch a server the wrong way, or keep it there. A
    Mac rotation's paired file is let through: it moves the server to the panel's key, without which it can take no
    suspend file at all."""
    if open_rotation_of(file) is None and not _fits_status(file, client):
        prechecks.refuse("file_not_current")


def _deliver_to_returned(now) -> None:
    """A server that came back into service after the others confirmed a suspend or un-suspend gets the client's
    confirmed file (``returned_file``), and again every hour until it confirms: a confirmed file is no longer one of
    ``_auto_files``. Until then the client is pending (``deployments.suspension``)."""
    # guard: unscoped-ok: system sweep over the clients that were ever suspended or un-suspended
    asked = SigningRequest.objects.filter(kind__in=SUSPENSION_KINDS).values("client_id")
    # guard: unscoped-ok: the same system sweep
    clients = Client.objects.filter(Q(pk__in=asked) | Q(status=Client.Status.SUSPENDED))
    for candidate in clients.exclude(status=Client.Status.ARCHIVED).order_by("pk"):
        try:
            if not on_the_other_mode(candidate):
                continue
            with transaction.atomic(), audit.batch():
                client = _lock_client(candidate.pk)
                found, _ = returned_file(client)
                if found is None:
                    continue  # the pending alert says why (``deployments.suspension``)
                file = _lock_file(found.pk)
                behind = [server.pk for server in on_the_other_mode(client)]
                for server in targets(file).filter(pk__in=behind).select_for_update(no_key=True).order_by("pk"):
                    if _returned_due(file, server, now):
                        _start(client, file, server, T.SUSPENSION_RETRY, now)
        except Exception:
            logger.exception("the delivery to the returned servers of client %s failed in the tick", candidate.pk)


def _returned_due(file: FeatureFile, server: Server, now) -> bool:
    # guard: unscoped-ok: this server's own deliveries of the client's files (a system read)
    rows = FeatureDelivery.objects.filter(server=server, file__client_id=file.client_id)
    if rows.filter(state__in=FeatureDelivery.ACTIVE).exists():
        return False  # another file is on its way to it: the next tick looks again
    if rows.filter(state=D.CONFIRMED, file__version__gt=file.version).exists():
        return False  # its installer refuses an older file
    last = rows.filter(file=file).order_by("-created_at").first()
    return last is None or now - (last.finished_at or last.created_at) >= RETRY_EVERY


def _start(client: Client, file: FeatureFile, server: Server, trigger: str, now) -> None:
    try:
        check_delivery(client, server)
    except CheckRefused as exc:
        row = _create(file, server, trigger, state=D.REFUSED, result=exc.code, finished_at=now)
        _record_requested(row, file, refusal=exc.code)
        alerts.open_alert(
            DELIVERY_ALERT, Severity.WARNING, subject_type=Subject.SERVER, subject_id=server.pk,
            text=f"Features file version {file.version} could not be sent to server {server.label}: {exc.code}.",
            dedupe=delivery_dedupe(DELIVERY_ALERT, server.pk, file.pk),
        )  # fmt: skip
        return
    try:
        with transaction.atomic():
            row = _create(file, server, trigger)
    except IntegrityError:
        return  # another delivery took the server meanwhile: the next tick tries again
    _record_requested(row, file)
    transaction.on_commit(lambda: _send(row.pk))


def mac_key_dedupe(server_id) -> str:
    return f"{MAC_KEY_ALERT}:server:{server_id}"


def _mac_key_alerts(now) -> None:
    """GAP 7: a warning per server still on the Mac key (``on_mac_key``) whose Mac-signed file, as the server reports
    it, has 10 days or fewer left: the panel cannot renew it (only the owner's Mac signs for that server), so only a new
    Mac rotation reaches it. Resolved once the server is off the Mac key or its file has more time."""
    from notifications.models import Alert

    due: set = set()
    # guard: unscoped-ok: the clients with a partly confirmed move (a system sweep)
    partial = MacRotation.objects.filter(state=MacRotation.State.PARTIAL).values_list("client_id", flat=True)
    # guard: unscoped-ok: their names, for the alert's text (a system read)
    for client in Client.objects.filter(pk__in=partial).exclude(status=Client.Status.ARCHIVED):
        # guard: unscoped-ok: the servers of the client still on the Mac key (a system read)
        for server in Server.objects.filter(pk__in=on_mac_key(client.pk)):
            reported = reported_features(server.pk)
            if reported is None or reported.expires_at is None or reported.expires_at - now > RENEW_AT:
                continue
            due.add(server.pk)
            alerts.open_alert(
                MAC_KEY_ALERT, Severity.WARNING, subject_type=Subject.SERVER, subject_id=server.pk,
                text=(
                    f"Server {server.label} of {client.name} ({client.slug}) still runs a features file signed by the "
                    f"Mac key, expiring on {_cairo_day(reported.expires_at)} (Cairo). The panel cannot renew it: "
                    "move the server to the panel's key with a new Mac rotation."
                ),
                dedupe=mac_key_dedupe(server.pk),
            )  # fmt: skip
    # guard: unscoped-ok: the open alerts of this kind whose condition is gone (a system read)
    open_ = Alert.objects.filter(kind=MAC_KEY_ALERT, resolved_at__isnull=True).values_list("subject_id", flat=True)
    for server_id in set(open_) - due:
        alerts.resolve_alert(mac_key_dedupe(server_id))


def running_expiry(client_id, expires_at: datetime) -> datetime:
    """GAP 7: the earliest expiry of the file each server of the client in service actually runs (its newest
    confirmed delivery), or ``expires_at`` (the newest confirmed file's) if that is earlier or nothing was delivered.
    While a client is partly moved its servers may run different files: one server's expiry is never hidden by
    another's newer file. The signer's renewal uses the same rule (``features.signer.running_expiry``)."""
    newest: dict = {}
    # guard: unscoped-ok: the confirmed deliveries of the client's servers in service (a system read)
    rows = FeatureDelivery.objects.filter(
        client_id=client_id,
        state=D.CONFIRMED,
        server__status__in=prechecks.IN_SERVICE,
        server__archived_at__isnull=True,
    ).values_list("server_id", "file__version", "file__expires_at")
    for server_id, version, expires in rows:
        if server_id not in newest or version > newest[server_id][0]:
            newest[server_id] = (version, expires)
    return min([expires_at, *(expires for _, expires in newest.values())])


def _renewal_alerts(now) -> None:
    """Per client that is not archived, from its newest confirmed file: the critical alerts of design/phase-3.md §3.6,
    each deduplicated per client and cause, resolved once the condition is gone (a newer file confirmed)."""
    # guard: unscoped-ok: system sweep over the clients' newest confirmed files
    confirmed = FeatureFile.objects.filter(state=F.CONFIRMED).order_by("client_id", "-version")
    newest: dict = {}
    for row in confirmed.select_related("client"):
        newest.setdefault(row.client_id, row)
    # guard: unscoped-ok: the clients whose alerts may be open (a system read)
    for client in Client.objects.all():
        file = newest.get(client.pk)
        active = client.status != Client.Status.ARCHIVED and file is not None
        expires = running_expiry(client.pk, file.expires_at) if file is not None else None
        causes = {
            "10_days": active and now >= expires - RENEW_AT + LATE,
            "3_days": active and now >= expires - LAST_DAYS,
            "expired": active and now >= expires,
        }
        for cause, due in causes.items():
            dedupe = renewal_dedupe(client.pk, cause)
            if not due:
                alerts.resolve_alert(dedupe)
                continue
            day = _cairo_day(expires)
            if cause == "expired":
                kind = EXPIRED_ALERT
                text = (
                    f"Features file of {client.name} ({client.slug}) expired on {day} (Cairo): the platform switches "
                    "its modules off. The renewal is not confirmed."
                )
            else:
                kind = RENEWAL_ALERT
                left = "10 days" if cause == "10_days" else "3 days"
                text = (
                    f"Features file of {client.name} ({client.slug}): the renewal is not confirmed with {left} or "
                    f"less left. It expires on {day} (Cairo). The panel retries every hour."
                )
            alerts.open_alert(
                kind, Severity.CRITICAL, subject_type=Subject.CLIENT, subject_id=client.pk, text=text, dedupe=dedupe
            )


def tick(now=None) -> None:
    """Beat, every minute, on the default worker."""
    now = now or timezone.now()
    chain_events()
    steps = (
        _expire,
        _first_gated_orphans,
        _settle_from_reports,
        _fail_expired,
        _fail_expired_rotations,
        _deliver_automatically,
        _deliver_to_returned,
        _renewal_alerts,
        _mac_key_alerts,
    )
    for step in steps:
        try:
            step(now)
        except Exception:
            logger.exception("a step of the features delivery tick failed")
    chain_events()
    from . import suspension  # here: suspension reads this module

    try:
        suspension.watch(now)  # PR 3i: "suspension pending" and its alert, after this tick's confirmations
    except Exception:
        logger.exception("the suspension watch of the features delivery tick failed")
