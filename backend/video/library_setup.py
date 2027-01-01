"""A client's video library set up from start to end by one job (``setup``), and the same job with a new key of the
library (``rotate``). What the database holds of it; no network here: ``remote.video_setup_jobs`` does the work.

**The four steps**, kept on the job (``VideoLibraryJob.steps``) as the worker goes: ``create`` (the library, when the
client has none), ``settings`` (protection, player, watermark), ``server`` (the library's values on every server of the
client in service) and ``test`` (the webhook, then a test message). A new setup looks first and does only what is not
done. A step that cannot go on yet is ``waiting`` with a word for what it waits for; that is no failure.

**The library's key.** The service makes no key by its API, so an Owner pastes it once (``job.needs`` asks for it). Web
seals it to the ssh-worker (``vault.services.seal_to``) and cannot open it again; the job erases it when it takes it,
when it ends, and ten minutes after it was given. What stays is a fingerprint and the last four characters
(``VideoLibraryKey``). The other secrets are read from the service by the ssh-worker and live in its memory only.

**Is a server right?** It answers with fingerprints (platform VSTREAM_VIDEO.md), never a value. After a change without
a clear end (``VideoServerKey.unsure``) its answer is not enough: the file may be ahead of what runs, so the values are
sent again and the server finishes or goes back.

**An old key** still works after a new one: no API deletes it. ``old_key`` reminds until a person says it is deleted."""

from __future__ import annotations

import hashlib
import hmac
import logging
import re
import uuid
from dataclasses import dataclass
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from core.security import constant_time_equals
from fleet.models import DELIVERY_STATUSES, Client, Server
from notifications import services as alerts
from notifications.models import Severity, Subject
from vault import services as vault

from . import library_jobs as jobs
from .models import VideoLibraryJob, VideoLibraryKey, VideoSealingLock, VideoServerKey

logger = logging.getLogger(__name__)

A, S = VideoLibraryJob.Action, VideoLibraryJob.State
ACTIONS = (A.SETUP, A.ROTATE)
TASK, LOCK_TASK = "remote.video_setup_jobs.run", "remote.video_setup_jobs.write_lock"
CREATE, SETTINGS, SERVER, TEST = NAMES = ("create", "settings", "server", "test")
QUEUED, WAITING, RUNNING, DONE, FAILED, UNKNOWN = "queued", "waiting", "running", "done", "failed", "unknown"
NEEDS_KEY = "library_key"
NOT_DEPLOYED, NO_SERVER, ROLLBACK_FAILED = "not_deployed", "no_server", "rollback_failed"
KEY_TIME = timedelta(minutes=10)
STEP_LIMIT = timedelta(minutes=25)  # from the last thing the worker wrote: one server's change may take 15
LOCK_AGE = timedelta(days=1)  # the lock is written again this often, so that a new SSH_KEK is soon followed
SITE_ALERT = "video.site_at_risk"
KEY_FORM = re.compile(r"[A-Za-z0-9._~+/=:@%,-]{16,512}")  # what a client's server takes


class Ended(Exception):
    """The job is not running any more (its deadline passed): nothing more is done for it."""


# --- the key --------------------------------------------------------------------------------------------------------


def fingerprint(library_uuid, name: str, value: str) -> str:
    """The platform's own (video-install.sh), so that a server's answer can be compared."""
    text = f"edtech-video/1:{name}:{value}"
    return hmac.new(str(library_uuid).encode(), text.encode(), hashlib.sha256).hexdigest()[:16]


def _context(job_id, client_id) -> str:
    return f"video.VideoLibraryJob|{job_id}|{client_id}|library_key"


def seal(row: VideoLibraryJob, key: str) -> bool:
    """Puts the key on a job that is not saved yet. False: the ssh-worker has not written its lock."""
    lock = VideoSealingLock.objects.first()  # guard: unscoped-ok: the one public row, no client's data
    if lock is None:
        return False
    row.sealed_key = vault.seal_to(lock.public, key.encode(), context=_context(row.pk, row.client_id))
    row.sealed_until = timezone.now() + KEY_TIME
    return True


def open_key(job_id, client_id, sealed: str) -> str:
    """In the ssh-worker only. ``vault.DecryptionError``: it was sealed to another lock."""
    return vault.open_sealed(sealed, context=_context(job_id, client_id)).decode()


def write_lock() -> None:
    """In the ssh-worker only: what web seals to."""
    values = {"public": vault.sealing_public(), "written_at": timezone.now()}
    VideoSealingLock.objects.update_or_create(  # guard: unscoped-ok: the one public row, no client's data
        id=VideoSealingLock.ONLY, defaults=values
    )


def tick(now=None) -> None:
    """Beat, every minute, on the default worker: erases a pasted key that is ten minutes old, whatever its job does,
    and asks the ssh-worker for its lock when there is none or it is a day old."""
    now = now or timezone.now()
    # guard: unscoped-ok: a system sweep: it only erases
    VideoLibraryJob.objects.filter(sealed_until__lte=now).update(sealed_key="", sealed_until=None, waited_too_long=True)
    # guard: unscoped-ok: the one public row, no client's data
    if not jobs.enabled() or VideoSealingLock.objects.filter(written_at__gt=now - LOCK_AGE).exists():
        return
    from celery import current_app

    try:
        current_app.send_task(LOCK_TASK, args=[], expires=55)
    except Exception:  # the broker is down: the next minute asks again
        logger.warning("could not ask for the sealing lock")


# --- the steps ------------------------------------------------------------------------------------------------------


def step(name: str, state: str, code: str = "", **more) -> dict:
    at = timezone.now().isoformat() if state in (DONE, FAILED, UNKNOWN) else None
    return {"name": name, "state": state, "failure_code": code, "at": at, **more}


def first_steps(has_library: bool) -> list[dict]:
    """Of a job that waits for the worker."""
    states = [DONE if has_library else QUEUED, QUEUED if has_library else WAITING, WAITING, WAITING]
    steps = [step(name, state) for name, state in zip(NAMES, states, strict=True)]
    if has_library:
        steps[0]["at"] = None  # not now: the link says when
    return steps


def stop_steps(steps: list[dict], state: str, code: str) -> list[dict]:
    """The steps of a job that stopped: what was under way, a server included, ended so."""
    stopped = []
    for row in steps:
        if row["state"] == RUNNING:
            servers = {"servers": stop_steps(row["servers"], state, code)} if "servers" in row else {}
            row = {**row, "state": state, "failure_code": code, "at": timezone.now().isoformat(), **servers}
        stopped.append(row)
    return stopped


def _running(job_id) -> tuple[Client, VideoLibraryJob]:
    found = jobs._locked(job_id)
    if found is None or found[1].state != S.RUNNING:
        raise Ended
    return found


def save(job_id, steps: list[dict], *, before=None, after=None, servers_ready: bool = False, test_sent=None) -> None:
    """What the worker did so far, before it goes on. ``before``, ``after``: rows of ``library_jobs.compare``."""
    with transaction.atomic():
        _, row = _running(job_id)
        row.steps, row.deadline = steps, timezone.now() + STEP_LIMIT
        if before is not None:
            row.settings_before = before
        if after is not None:
            row.settings_found = after
        row.servers_ready = row.servers_ready or servers_ready
        row.test_sent = test_sent if test_sent is not None else row.test_sent
        row.save()


def finish(job_id, steps: list[dict], code: str = "", *, unsure: bool = False, needs: str = "") -> None:
    with transaction.atomic():
        _, row = _running(job_id)
        row.steps, row.needs = steps, needs
        jobs._end(row, S.UNKNOWN if unsure else S.FAILED if code else S.DONE, code)


def found_library(job_id, library_uuids: list) -> str:
    """A library of the client's name is there already: a person decides whose it is. The code says whether it is
    another client's, whose number is not told here."""
    with transaction.atomic():
        client, row = _running(job_id)
        only = library_uuids[0] if len(library_uuids) == 1 else None
        taken = jobs._another_has(client, only)
        row.library_uuid = None if taken else only
        row.save()
        return "library_of_another" if taken else "library_exists"


def made_library(job_id, library_uuid: uuid.UUID) -> bool:
    """Links the library that was just made, at once: a later step that fails must not lose it."""
    with transaction.atomic():
        client, row = _running(job_id)
        linked = jobs.link(client, library_uuid, row.requested_by)
        row.library_uuid = None if linked is None else library_uuid
        row.link_version = linked.version if linked else None
        row.save()
        return linked is not None


# --- the servers ----------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Target:
    server_id: uuid.UUID
    label: str
    deployed: bool
    unsure: bool


def _in_service(client_id):
    # guard: unscoped-ok: the servers of a client whose reader the caller has checked, or of the system's own job
    rows = Server.objects.filter(client_id=client_id, archived_at__isnull=True, status__in=DELIVERY_STATUSES)
    return rows.order_by("label", "pk")


def targets(client_id) -> list[Target]:
    # guard: unscoped-ok: whether each server of the system's own job ended its last change clearly
    unsure = set(VideoServerKey.objects.filter(client=client_id, unsure=True).values_list("server_id", flat=True))
    return [
        Target(row.pk, row.label, row.installed_release_id is not None, row.pk in unsure)
        for row in _in_service(client_id)
    ]


def _keys(client_id, library_uuid):
    # guard: unscoped-ok: that a library has keys, for a caller that has checked its client's reader or the job
    return VideoLibraryKey.objects.filter(client_id=client_id, library_uuid=library_uuid)


def expected(client_id, library_uuid) -> str:
    """The fingerprint of the key the servers must have; "": the panel knows of none."""
    newest = _keys(client_id, library_uuid).filter(deleted_at__isnull=True).first()
    return newest.fingerprint if newest else ""


def _held(server_id, client_id) -> VideoServerKey:
    # guard: unscoped-ok: the row of one server of the system's own job
    row = VideoServerKey.objects.select_for_update(no_key=True).filter(server=server_id).first()
    if row is None:
        row = VideoServerKey(server_id=server_id, client_id=client_id)
    if row.client_id != client_id:  # the server was another client's: what it had then is no more
        row.client_id, row.held, row.set_at, row.unsure = client_id, None, None, False
    return row


def sending(job_id, server_id) -> None:
    """Just before the values are sent: from here on only a clear answer says what the server has."""
    with transaction.atomic():
        client, _ = _running(job_id)
        row = _held(server_id, client.pk)
        row.unsure = True
        row.save()


def answered(job_id, server_id, *, unsure: bool) -> None:
    """The server did not take the values. ``unsure``: what it has now is still not known."""
    with transaction.atomic():
        client, _ = _running(job_id)
        row = _held(server_id, client.pk)
        row.unsure = unsure
        row.save()


def has_key(job_id, server_id, prints: str, last4: str = "", *, given: bool) -> None:
    """The server has the library's values, with this key. ``given``: it was pasted now, so it is the one that every
    server must have, also when it is an older one that came back. ``last4`` empty: the panel never saw the key."""
    with transaction.atomic():
        client, job = _running(job_id)
        key, _ = _keys(client.pk, job.library_uuid).get_or_create(
            client_id=client.pk, library_uuid=job.library_uuid, fingerprint=prints,
            defaults={"last4": last4, "given_by": job.requested_by},
        )  # fmt: skip
        if given and (key.deleted_at is not None or _keys(client.pk, job.library_uuid).first() != key):
            key.current_at, key.deleted_at, key.deleted_by = timezone.now(), None, None  # it works: not deleted
            key.save()
        row = _held(server_id, client.pk)
        if row.held_id != key.pk or row.unsure:
            row.held, row.set_at = key, timezone.now()
        row.unsure = False
        row.save()


# --- what the page shows --------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Connection:
    last4: str
    key_set_at: object
    servers: list[dict]  # id, label, set_at (or None), current: has the key shown, unsure: nobody knows what it has


def connection(client_id, library_uuid) -> tuple[Connection | None, VideoLibraryKey | None, object]:
    """``(what the servers have, an older key that nobody said is deleted, since when it is the older one)``."""
    keys = list(_keys(client_id, library_uuid))
    servers = list(_in_service(client_id))
    # guard: unscoped-ok: the rows of the servers read above
    rows = VideoServerKey.objects.filter(client=client_id, server__in=servers, held__in=keys)
    held = {row.server_id: row for row in rows}
    if not held:
        return None, None, None
    # guard: unscoped-ok: which of these servers had a change without a known end
    doubt = VideoServerKey.objects.filter(client=client_id, server__in=servers, unsure=True)
    unsure = set(doubt.values_list("server_id", flat=True))
    newest = next(key for key in keys if any(row.held_id == key.pk for row in held.values()))
    shown = Connection(
        newest.last4,
        min(row.set_at for row in held.values() if row.held_id == newest.pk),
        [
            {
                "id": row.pk,
                "label": row.label,
                "set_at": held[row.pk].set_at if row.pk in held else None,
                "current": row.pk in held and held[row.pk].held_id == newest.pk and row.pk not in unsure,
                "unsure": row.pk in unsure,
            }
            for row in servers
        ],
    )
    have = {pk for pk, row in held.items() if row.held_id == newest.pk}
    if unsure or held.keys() - have or any(row.installed_release_id and row.pk not in have for row in servers):
        return shown, None, None  # a server has the older one, or nobody knows which one it has
    older = next((key for key in keys if key.deleted_at is None and key.current_at < newest.current_at), None)
    return shown, older, newest.current_at if older else None


# --- the end, on the default worker ---------------------------------------------------------------------------------


def chain(client: Client, row: VideoLibraryJob) -> None:
    """The alert about a site that a server could not bring back by itself, and, as a warning, about a server whose
    last change has no known end. What the servers said counts, not how the job ended: an error after it hides nothing.
    Closed once every server that runs a release has the values: one without a release has no site to be down."""
    dedupe = f"{SITE_ALERT}:client:{client.pk}"
    servers = [server for one in row.steps or [] for server in one.get("servers", [])]
    told = [server.get("failure_code") for server in servers]
    running = [server["state"] for server in servers if server.get("failure_code") not in (NOT_DEPLOYED,)]
    if row.action not in (A.SETUP, A.ROTATE):
        return
    if ROLLBACK_FAILED in told:
        alerts.open_alert(
            SITE_ALERT,
            Severity.CRITICAL,
            subject_type=Subject.CLIENT,
            subject_id=client.pk,
            text=f"The site of client {client.name} may be down: the new video values did not work, and its server "
            f"could not put the old ones back. Look at the site and at the server now.",
            dedupe=dedupe,
            link=f"/clients/{client.pk}",
        )
    elif any(one.unsure for one in targets(client.pk)):
        alerts.open_alert(
            SITE_ALERT,
            Severity.WARNING,
            subject_type=Subject.CLIENT,
            subject_id=client.pk,
            text=f"A server of client {client.name} got new video values and its answer was lost, so nobody knows "
            f"which ones it runs with. Look at the site, then set the video library up again.",
            dedupe=dedupe,
            link=f"/clients/{client.pk}",
        )
    elif running and set(running) == {DONE}:
        alerts.resolve_alert(dedupe)


def same(one: str | None, other: str | None) -> bool:
    return bool(one) and bool(other) and constant_time_equals(one, other)
