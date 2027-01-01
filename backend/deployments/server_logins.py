"""Whose SSH key may log in to one server as ``deploy``, read and changed from the panel over the edtech-ops forced
command ``access show|add|remove`` (the platform's contract ``edtech-access/1``). Never root, and never the panel's own
key, which lives in another file.

**The people** are the list of ``fleet.access_keys``. What stands on a server is what the server said last
(``ServerLogins``); a change is a ``ServerLoginJob`` for the ssh-worker, which runs one at a time, in order.

**Asking** needs ``servers.access.manage`` and a fresh code (step-up ``servers.access``); every Owner is emailed when it
is asked for, and an added key is an alert until an Owner marks it seen, so that nobody puts one on
a server unseen. Reading needs the permission alone.

**A repeat is safe**: the server answers ``unchanged``. So there is no version to compare, and a later change of the
same key simply replaces an earlier one that has not ended.

**A removal goes wherever the key is**: also to a server that has no client now or has moved to another one. The server
is asked by the client's name it knows, so the last one it answered to is tried first, then the others the panel used.
An archived server is out of reach: its removal ends as an alert, which an Owner closes.

**No clear answer** (``unclear``): the panel never guesses. It reads the server again by itself, and that read decides.
A removal that failed, or is still unclear after an hour, is an alert: somebody may still be able to log in."""

from __future__ import annotations

import json
import logging
import re
import unicodedata
from dataclasses import dataclass
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone

from accounts import services as accounts
from audit import services as audit
from fleet import services as fleet
from fleet.models import AccessKey, AccessKeyPlacement, Client, Server
from notifications import services as alerts
from notifications.models import OWNERS, Severity, Subject
from rbac import services as rbac

from . import prechecks
from .exceptions import CheckRefused, Conflict, Forbidden, Invalid
from .models import Deployment, ServerLoginJob, ServerLogins, ServerPrepare

logger = logging.getLogger(__name__)
access_keys = fleet.access_keys

PERMISSION, PURPOSE = access_keys.PERMISSION, access_keys.PURPOSE
J, A = ServerLoginJob.State, ServerLoginJob.Action
TASK = "remote.server_login_jobs.run"
ALERT = "server.access_not_removed"
ADDED = "server.access_added"
GONE = ":archived"  # ends the dedupe key of a removal that failed because the server is out of reach
QUEUE_LIMIT = timedelta(hours=1)  # the ssh-worker runs one task at a time: a change may wait behind deploys
RUN_LIMIT = timedelta(minutes=5)
SETTLE = timedelta(minutes=2)  # a read this soon after a lost answer may be too early to say "not applied"
REREAD = timedelta(minutes=10)
UNCLEAR_LIMIT = timedelta(hours=1)
DISPATCH_REJECTED = 126

NOT_OFFERED, UNREACHABLE, CONFIG, INTERNAL = "not_offered", "unreachable", "config", "internal"
NO_ANSWER, NOT_APPLIED, REPLACED = "no_answer", "not_applied", "replaced"
# What the server says about a change; any other word of it is ``internal``.
_FROM_SERVER = ("last_key", "not_managed", "panel_key", "too_many", "bad_key", "bad_label", "busy", "unsafe_file")
_TO_CONFIG = ("config", "wrong_client", "not_root", "usage", "bad_input")
_NO_CONNECTION = (
    "host_key_not_pinned", "host_hold", "no_ssh_key", "no_key", "server_state", "server_archived", "address_not_public",
    "host_key_unknown", "host_key_mismatch", "auth_refused", "unreachable", "timeout",
)  # fmt: skip
FINGERPRINT = re.compile(r"SHA256:[A-Za-z0-9+/]{43}")


# --- the server's answer ---------------------------------------------------------------------------------------------

_WORD = re.compile(r"[a-z_]{1,48}")
_TYPE = re.compile(r"[a-z0-9@.-]{1,64}")
_LABEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._@-]{0,63}")
_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
_ROW = {"fingerprint": FINGERPRINT, "type": _TYPE, "label": _LABEL, "added_by": _LABEL, "added_on": _DAY}
SHOWN_MAX = 500  # lines that are not from the panel. A limit of the page: every fingerprint is kept


@dataclass(frozen=True)
class Answer:
    status: str
    exit_code: int
    reason: str
    found: list[dict] | None  # the lines of the file as they are after the call


def _reject_constant(value: str):
    raise ValueError("non-standard JSON constant")


def _line(row) -> dict:
    if not isinstance(row, dict) or set(row) != {*_ROW, "managed"} or type(row["managed"]) is not bool:
        raise ValueError("line")
    for name, form in _ROW.items():
        if row[name] is not None and not (isinstance(row[name], str) and form.fullmatch(row[name])):
            if row["managed"]:
                raise ValueError(name)
            row = {**row, name: None}  # a line written by hand may hold anything: it must not hide the others
    if row["managed"] and row["fingerprint"] is None:
        raise ValueError("managed")
    return row


def parse_answer(lines: list[str], action: str, request_id: str) -> Answer | None:
    """The LAST line, one JSON object that answers this very request. None when anything is off."""
    try:
        data = json.loads(lines[-1], parse_constant=_reject_constant)
        if (data["step"], data["action"], data["request_id"]) != ("access", action, request_id):
            return None
        status, reason, code, rows = data["status"], data["reason"], data["exit_code"], data["keys"]
        if not _WORD.fullmatch(status) or type(code) is not int:
            return None
        if reason is not None and not _WORD.fullmatch(reason):
            return None
        if rows is not None and not isinstance(rows, list):
            return None
        found = None if rows is None else [_line(row) for row in rows]
    except (IndexError, KeyError, TypeError, ValueError, RecursionError):
        return None
    if code == 0 and found is None:
        return None
    return Answer(status, code, reason or "", found)


# --- what the page shows ---------------------------------------------------------------------------------------------


def _kept(server) -> ServerLogins | None:
    return ServerLogins.objects.filter(server=server).first()  # guard: unscoped-ok: callers checked PERMISSION


def _who(user) -> str | None:
    return (user.name or user.email) if user is not None else None


def _busy_state(job: ServerLoginJob | None) -> str:
    if job is None or job.state in (J.DONE, J.FAILED):
        return ""
    if job.state in (J.UNCLEAR, J.WAITING):
        return job.state
    return "adding" if job.action == A.ADD else "removing"


def view(server: Server) -> dict:
    """For a holder of ``servers.access.manage`` (the view checks it)."""
    kept = _kept(server)
    known = kept is not None and kept.read_at is not None
    if kept is not None and kept.last_read:
        state = NOT_OFFERED if kept.last_read in (NOT_OFFERED,) else "unreachable"
    else:
        state = "known" if known else "never_read"
    rows = sorted(kept.found, key=lambda row: not row["managed"]) if known else []
    found = {row["fingerprint"]: row for row in rows if row["fingerprint"]}  # twice there: the one by hand counts
    # guard: unscoped-ok: the changes of a server whose reader holds servers.access.manage (scope all)
    changes = ServerLoginJob.objects.filter(server=server).exclude(action=A.SHOW)
    changes = changes.select_related("requested_by", "entry")
    newest = {job.fingerprint: job for job in changes.order_by("fingerprint", "-created_at").distinct("fingerprint")}
    last = changes.order_by("-created_at").first()
    # guard: unscoped-ok: an active read or change of that server
    active = ServerLoginJob.objects.filter(server=server, state__in=ServerLoginJob.ACTIVE)
    job = active.order_by("-state", "created_at").first()  # the running one, else the next

    people, seen = [], set()
    # guard: unscoped-ok: servers.access.manage (scope all)
    for entry in AccessKey.objects.filter(removed_at__isnull=True).order_by("name", "created_at"):
        people.append(entry)
        seen.add(entry.fingerprint)
    # guard: unscoped-ok: servers.access.manage (scope all): people taken off the list whose login is still there
    gone = AccessKey.objects.filter(removed_at__isnull=False).exclude(fingerprint__in=seen)
    waiting = {one for one, row in newest.items() if _busy_state(row)}
    # guard: unscoped-ok: the same: where the panel sent a key, and no read since then said that it is not there
    sent = AccessKeyPlacement.objects.filter(server=server)
    sent = set(sent.values_list("entry__fingerprint", flat=True))
    for entry in (
        gone.filter(fingerprint__in={*found, *waiting, *sent})
        .order_by("fingerprint", "-created_at")
        .distinct("fingerprint")
    ):
        people.append(entry)
        seen.add(entry.fingerprint)

    def person(entry: AccessKey) -> dict:
        row = found.get(entry.fingerprint)
        kind = entry.public_line.split()[0]
        here = "on" if row else "off" if known and entry.fingerprint not in sent else "unknown"
        return {
            "id": str(entry.pk),
            "name": entry.name,
            "type": kind,
            "fingerprint": entry.fingerprint,
            "on_list": entry.removed_at is None,
            "can_add": entry.removed_at is None and kind != "ssh-rsa",
            "can_remove": row is None or row["managed"],
            "state": _busy_state(newest.get(entry.fingerprint)) or here,
            "added_on": row["added_on"] if row else None,
        }

    others = [
        {"fingerprint": row["fingerprint"], "type": row["type"], "label": row["label"], "can_remove": row["managed"]}
        for row in rows
        if row["fingerprint"] not in seen
    ]
    return {
        "state": state,
        "read_at": kept.read_at if known else None,
        "people": [person(entry) for entry in people],
        "other_keys": others[:SHOWN_MAX],
        "other_keys_more": max(len(others) - SHOWN_MAX, 0) + (kept.more if known else 0),
        "job": None if job is None else {
            "id": str(job.pk), "action": job.action, "state": job.state, "at": job.created_at,
        },
        "last_change": None if last is None else {
            "id": str(last.pk), "action": last.action,
            "name": last.entry.name if last.entry else None, "fingerprint": last.fingerprint,
            "state": last.state, "reason": last.reason or None, "by": _who(last.requested_by),
            "at": last.finished_at or last.created_at,
        },
    }  # fmt: skip


# --- asking ----------------------------------------------------------------------------------------------------------


def _send(job_id) -> None:
    """Sends the task by name (deployments never imports remote). The id only."""
    from celery import current_app

    try:
        current_app.send_task(TASK, args=[str(job_id)])
    except Exception:  # the broker is down: the tick ends the job at its deadline; nothing ran
        logger.warning("could not queue the server login job %s", job_id)


def _authorize(actor, request):
    actor, permissions = rbac.lock_actor(actor)
    if PERMISSION not in permissions:
        raise Forbidden(f"You need the {PERMISSION} permission.", "permission_denied")
    rbac.require_session(actor, request)
    return actor


def _retired(server: Server) -> bool:
    return server.archived_at is not None or server.status == Server.Status.DECOMMISSIONED


def _names(server: Server) -> list:
    """The clients whose name this server may know, the likeliest first. Asking by a wrong one changes nothing."""
    rows = {"server": server}
    found = [
        *ServerLogins.objects.filter(**rows).values_list("client", flat=True),  # guard: unscoped-ok: system read, names
        server.client_id,
    ]
    for model, more in ((ServerPrepare, {}), (Deployment, {}), (ServerLoginJob, {"state": J.DONE})):
        # guard: unscoped-ok: system read: under which client the panel last worked on this server
        found += model.objects.filter(**rows, **more).order_by("-created_at").values_list("client", flat=True)[:1]
    return list(dict.fromkeys(pk for pk in found if pk is not None))


def _lock_server(pk) -> Server:
    # guard: unscoped-ok: servers.access.manage (scope all) checked under the account lock
    rows = Server.objects.select_related("client").select_for_update(of=("self",), no_key=True)
    server = rows.filter(pk=pk, archived_at__isnull=True).first()
    if server is None:
        raise CheckRefused("The panel has no way in to this server.", "server_state")
    return server


def _word(text: str, longest: int) -> str:
    """``text`` as the platform's labels are written; "" when nothing of it can be."""
    plain = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Za-z0-9]+", "-", plain).strip("-")[:longest].strip("-")


def label_of(entry: AccessKey) -> str:
    """What the line on the server says whose it is: a short name, and the beginning of the panel's id."""
    return f"{_word(entry.name, 31) or 'person'}-{entry.pk.hex[:8]}"


def queue_show(server: Server, actor=None) -> ServerLoginJob | None:
    """A read of one server, or None when one is under way already."""
    try:
        with transaction.atomic():
            row = ServerLoginJob.objects.create(  # guard: unscoped-ok: checked by the caller, or the tick
                server=server, client_id=next(iter(_names(server)), None), action=A.SHOW, requested_by=actor,
                deadline=timezone.now() + QUEUE_LIMIT,
            )  # fmt: skip
    except IntegrityError:
        return None
    transaction.on_commit(lambda: _send(row.pk))
    return row


def _queue_change(actor, server: Server, action: str, fingerprint: str, entry: AccessKey | None) -> ServerLoginJob:
    """One change for the ssh-worker. The same one that still waits is enough; any other unfinished change of the same
    key is replaced, because this one runs after it and says what must be."""
    # guard: unscoped-ok: the changes of a server the caller holds the lock of
    open_ones = ServerLoginJob.objects.select_for_update(no_key=True).filter(server=server, fingerprint=fingerprint)
    for old in open_ones.filter(state__in=(*ServerLoginJob.ACTIVE, J.UNCLEAR, J.WAITING)).order_by("created_at"):
        if (old.state, old.action) == (J.QUEUED, action):
            return old
        _end(old, J.FAILED, REPLACED)
    client = server.client_id if action == A.ADD else next(iter(_names(server)), None)
    row = ServerLoginJob.objects.create(  # guard: unscoped-ok: checked by the caller
        server=server, client_id=client, action=action, fingerprint=fingerprint, entry=entry,
        label=label_of(entry) if action == A.ADD else "",
        asked_by=(_word(actor.name, 40) or "panel") if action == A.ADD else "",
        requested_by=actor, deadline=timezone.now() + QUEUE_LIMIT, approved_by=actor, approved_at=timezone.now(),
    )  # fmt: skip
    if action == A.ADD:
        access_keys.record_placements(server.pk, [entry.pk])  # from now on it may be there: nothing hides that
    transaction.on_commit(lambda: _send(row.pk))
    return row


def _tell_owners(subject: str, body: str) -> None:
    transaction.on_commit(lambda: accounts.notify_owners(subject, body))


def _asked(actor, jobs: list[ServerLoginJob], action: str, fingerprint: str, request) -> None:
    audit.record(
        "server_access.change_requested", actor=actor, target_type="server", target_id=jobs[0].server_id,
        request=request, details={
            "change": action, "fingerprint": fingerprint, "job_ids": [str(job.pk) for job in jobs],
            "server_ids": [str(job.server_id) for job in jobs],
        },
    )  # fmt: skip


def refresh(actor, server: Server, *, request=None) -> None:
    with transaction.atomic():
        actor = _authorize(actor, request)
        queue_show(_lock_server(server.pk), actor)


def _check_may_get_keys(server: Server) -> None:
    if server.client is None:
        raise CheckRefused("This server belongs to no client.", "server_state")
    if server.client.status == Client.Status.ARCHIVED:
        raise CheckRefused("This client is archived.", "client_archived")
    prechecks.check_channel(server.client, server)


@audit.refusals("server_access.change_requested", target_type="server", target_arg="server")
def add(actor, server: Server, *, entry_id=None, name: str = "", public_key: str = "", request=None) -> None:
    """Puts a person's key on the server: one of the list, or a new one, which joins the list too."""
    with transaction.atomic(), audit.batch():
        actor = _authorize(actor, request)
        _check_may_get_keys(server)  # before the code is asked for; again below, under the lock
        parsed = None
        if entry_id is None:
            parsed = access_keys.check(public_key)
            kind = parsed.kind
        else:
            # guard: unscoped-ok: servers.access.manage (scope all) checked under the account lock
            listed = AccessKey.objects.select_for_update(no_key=True).filter(removed_at__isnull=True)
            entry = listed.filter(pk=entry_id).first()
            if entry is None:
                raise Conflict("This person is not on the list any more.", "not_listed")
            kind = entry.public_line.split()[0]
        if kind == "ssh-rsa":
            raise Invalid("The servers take no new RSA key from the panel. Use ssh-ed25519.", "key_type")
        accounts.require_step_up(getattr(request, "staff_session", None), PURPOSE)
        if parsed is not None:
            entry = access_keys.put_on_list(actor, name, parsed, request)
        server = _lock_server(server.pk)  # after the person, as in ``remove_everywhere``
        _check_may_get_keys(server)
        job = _queue_change(actor, server, A.ADD, entry.fingerprint, entry)
        _asked(actor, [job], A.ADD, entry.fingerprint, request)
        _tell_owners(
            f"Server access: {entry.name} gets a login on {server.label}",
            f"{actor.email} asked the panel to put the SSH key of {entry.name} ({entry.fingerprint}) on the server "
            f"{server.label}, for the deploy login. If you did not expect this: remove it in the panel now, and change "
            "your panel password.",
        )
        alerts.open_alert(
            ADDED,
            Severity.WARNING,
            subject_type=Subject.SERVER,
            subject_id=server.pk,
            text=f"{actor.name or actor.email} put the SSH key of {entry.name} ({entry.fingerprint}) on the server "
            f"{server.label}. Did you expect it? Then mark this as seen. If not: remove the key on the server's page "
            "now, and change your panel password.",
            dedupe=f"{ADDED}:{job.pk}",
            audience=OWNERS,
            link=f"/servers/{server.pk}",
        )


def _removal_mail(actor, who: str, fingerprint: str, servers: list[Server]) -> None:
    where = ", ".join(server.label for server in servers)
    _tell_owners(
        f"Server access: the key of {who} comes off {len(servers)} server(s)",
        f"{actor.email} asked the panel to take the SSH key of {who} ({fingerprint}) off: {where}. A session that is "
        "open now stays open until it ends. If a server does not do it, the panel raises an alert.",
    )


@audit.refusals("server_access.change_requested", target_type="server", target_arg="server")
def remove(actor, server: Server, *, fingerprint: str, request=None) -> None:
    """Takes a key off the server, by its fingerprint: also one that the panel has no record of."""
    with transaction.atomic(), audit.batch():
        actor = _authorize(actor, request)
        server = _lock_server(server.pk)  # alone: a lock on the person would be taken in the wrong order here
        if not FINGERPRINT.fullmatch(fingerprint):
            raise Invalid("This is not a fingerprint.", "bad_fingerprint")
        prechecks.check_way_in(server)
        accounts.require_step_up(getattr(request, "staff_session", None), PURPOSE)
        entry = _entry(fingerprint)
        job = _queue_change(actor, server, A.REMOVE, fingerprint, entry)
        _asked(actor, [job], A.REMOVE, fingerprint, request)
        _removal_mail(actor, entry.name if entry else "somebody who is not on the list", fingerprint, [server])


def _entry(fingerprint: str) -> AccessKey | None:
    """The listed person with this key, else the one removed last."""
    rows = AccessKey.objects.filter(fingerprint=fingerprint)  # guard: unscoped-ok: servers.access.manage (scope all)
    return rows.filter(removed_at__isnull=True).first() or rows.order_by("-removed_at").first()


def lines_for(server_id, *, sending: bool = False) -> list[tuple[object, str]]:
    """The listed people's keys that "Prepare server" puts there (``access_keys.listed_lines``), without those that
    somebody took off this very server: a removal lasts until the key is added there again, or the person is listed
    anew. Also a removal that failed or has no clear answer.

    ``sending``: written down as standing there in the same transaction, which holds the list: whoever leaves either
    left before this, or finds this server and gets a removal that runs after it."""
    # guard: unscoped-ok: a system read for the ssh-worker, and a check before Prepare
    changes = ServerLoginJob.objects.filter(server=server_id).exclude(action=A.SHOW)
    newest = changes.order_by("fingerprint", "-created_at").distinct("fingerprint")
    off = {job.fingerprint: job.created_at for job in newest if job.action == A.REMOVE}
    if not sending:
        return access_keys.listed_lines(off)
    with transaction.atomic():
        lines = access_keys.listed_lines(off, lock=True)
        access_keys.record_placements(server_id, [pk for pk, _line in lines])
    return lines


def _standing_on(entry: AccessKey) -> list[Server]:
    """Every server that has the key or may have it: what a server said last, and where the panel sent it. Also one
    without a client, and an archived one: nobody may hear "on no server" while the key still opens one."""
    # guard: unscoped-ok: servers.access.manage (scope all) checked under the account lock
    sent = set(AccessKeyPlacement.objects.filter(entry__fingerprint=entry.fingerprint).values_list("server", flat=True))
    # guard: unscoped-ok: servers.access.manage (scope all) checked by the caller
    said = ServerLogins.objects.filter(found__contains=[{"fingerprint": entry.fingerprint}])
    # guard: unscoped-ok: servers.access.manage (scope all) checked by the caller
    going = ServerLoginJob.objects.filter(
        fingerprint=entry.fingerprint, action=A.ADD, state__in=(*ServerLoginJob.ACTIVE, J.UNCLEAR)
    )
    found = sent | set(said.values_list("server", flat=True)) | set(going.values_list("server", flat=True))
    # guard: unscoped-ok: servers.access.manage (scope all) checked by the caller
    rows = Server.objects.select_related("client").select_for_update(of=("self",), no_key=True)
    return list(rows.filter(pk__in=found).order_by("pk"))


@audit.refusals("server_access.removed", target_type="server_access", target_arg="entry_id")
def remove_everywhere(actor, entry_id, *, request=None) -> AccessKey:
    """Somebody leaves: off the list, and off every server that has the key or may have it. A server that cannot be
    reached gets its job too, so that it ends in an alert and not in silence. Also for somebody who is off the list
    already and still stands on a server."""
    with transaction.atomic(), audit.batch():
        actor = _authorize(actor, request)
        # guard: unscoped-ok: servers.access.manage (scope all) checked under the account lock
        entry = AccessKey.objects.select_for_update(no_key=True).filter(pk=entry_id).first()
        if entry is None:
            raise Conflict("This person is not on the list any more.", "not_listed")
        accounts.require_step_up(getattr(request, "staff_session", None), PURPOSE)
        servers = _standing_on(entry)
        if entry.removed_at is None:
            access_keys.take_off_list(actor, entry, request, leaving=len(servers))
        if servers:
            jobs = [_queue_change(actor, server, A.REMOVE, entry.fingerprint, entry) for server in servers]
            _asked(actor, jobs, A.REMOVE, entry.fingerprint, request)
            _removal_mail(actor, entry.name, entry.fingerprint, servers)
    return entry


def still_on(entry: AccessKey) -> list[dict]:
    """Where the key is or may be, for the answer."""
    with transaction.atomic():
        return [
            {"id": str(server.pk), "label": server.label, "archived": _retired(server)}
            for server in _standing_on(entry)
        ]


# --- the ssh-worker's side -------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Claim:
    job_id: object
    server_id: object
    action: str


def _lock(pk) -> ServerLoginJob | None:
    # guard: unscoped-ok: the task's own job
    rows = ServerLoginJob.objects.select_related("server", "client", "entry")
    return rows.select_for_update(no_key=True, of=("self",)).filter(pk=pk).first()


def _end(row: ServerLoginJob, state: str, reason: str = "") -> None:
    row.state, row.reason, row.finished_at, row.deadline = state, reason, timezone.now(), None
    row.save()


def _fail(row: ServerLoginJob, reason: str) -> None:
    """Nothing was changed. A read that failed keeps the old list, with its old time, and the page says so."""
    _end(row, J.FAILED, reason)
    if row.action == A.SHOW or reason in (NOT_OFFERED,):
        # guard: unscoped-ok: system write of what the ssh-worker found
        ServerLogins.objects.update_or_create(server_id=row.server_id, defaults={"last_read": reason})


def claim(job_id) -> Claim | None:
    """The ssh-worker takes the job once; the server must still be the client's and its channel usable."""
    with transaction.atomic():
        row = _lock(job_id)
        if row is None or row.state != J.QUEUED:
            return None
        try:
            if row.action == A.ADD:
                prechecks.check_channel(row.client, row.server)
            else:
                prechecks.check_way_in(row.server)
        except CheckRefused as exc:
            _fail(row, UNREACHABLE if exc.code in _NO_CONNECTION else INTERNAL)
            return None
        if row.client is None:  # the panel never worked on this server: it does not know how to ask
            _fail(row, CONFIG)
            return None
        if row.action == A.ADD:
            if row.approved_at is None:
                _fail(row, INTERNAL)
                return None
            if row.entry.removed_at is not None:  # taken off the list while this waited
                _fail(row, REPLACED)
                return None
        row.state, row.deadline = J.RUNNING, timezone.now() + RUN_LIMIT
        row.save()
        return Claim(row.pk, row.server_id, row.action)


def _keep(row: ServerLoginJob, found: list[dict]) -> None:
    named, nameless = [one for one in found if one["fingerprint"]], [one for one in found if not one["fingerprint"]]
    found, more = named + nameless[:SHOWN_MAX], max(len(nameless) - SHOWN_MAX, 0)
    # guard: unscoped-ok: system write of what the ssh-worker found
    ServerLogins.objects.update_or_create(
        server_id=row.server_id,
        defaults={"found": found, "read_at": timezone.now(), "last_read": "", "client": row.client, "more": more},
    )
    prints = {line["fingerprint"] for line in found if line["fingerprint"]}
    _settle(row.server_id, prints)
    access_keys.sync_placements(row.server_id, prints)
    # guard: unscoped-ok: a key that is on its way, or whose answer was lost, may still get there
    coming = ServerLoginJob.objects.filter(server=row.server_id, action=A.ADD)
    coming = coming.filter(state__in=(*ServerLoginJob.ACTIVE, J.UNCLEAR))
    access_keys.record_placements(row.server_id, set(coming.values_list("entry", flat=True)))


def _settle(server_id, prints: set[str]) -> None:
    """The list decides what became of a change whose answer was lost."""
    now = timezone.now()
    # guard: unscoped-ok: the unclear changes of the server that was just read
    for old in ServerLoginJob.objects.select_for_update(no_key=True).filter(server=server_id, state=J.UNCLEAR):
        if (old.fingerprint in prints) == (old.action == A.ADD):
            _end(old, J.DONE)
        elif old.finished_at <= now - SETTLE:
            _end(old, J.FAILED, NOT_APPLIED)


def _ask_by_next_name(row: ServerLoginJob) -> bool:
    """The server knows itself by another name, and did nothing: the same job again, by the next name."""
    names = _names(row.server)
    later = names[names.index(row.client_id) + 1 :] if row.client_id in names else []
    if not later:
        return False
    row.client_id, row.state, row.deadline = later[0], J.QUEUED, timezone.now() + QUEUE_LIMIT
    row.save()
    transaction.on_commit(lambda: _send(row.pk))
    return True


def record(job_id, outcome, *, refusal: str = "") -> None:
    """What the session returned. ``outcome`` None: ``refusal`` says why there was none, and nothing ran, except for
    ``worker_error``, after which nobody knows."""
    with transaction.atomic():
        # The server before its jobs, as whoever asks for a change does: an answer may settle other jobs too.
        # guard: unscoped-ok: the task's own job
        server_id = ServerLoginJob.objects.filter(pk=job_id).values_list("server", flat=True).first()
        # guard: unscoped-ok: the same: a lock
        Server.objects.select_for_update(no_key=True).filter(pk=server_id).first()
        row = _lock(job_id)
        if row is None or row.state != J.RUNNING:
            return
        show = row.action == A.SHOW
        if outcome is None and (show or refusal not in ("worker_error",)):
            _fail(row, UNREACHABLE if refusal in _NO_CONNECTION else INTERNAL)
            return
        if outcome is not None and not outcome.lost and outcome.exit_status == DISPATCH_REJECTED:
            _fail(row, NOT_OFFERED)
            return
        answer = None
        if outcome is not None and not outcome.lost:
            answer = parse_answer(outcome.lines, row.action, str(row.pk))
        if answer is None or answer.exit_code != outcome.exit_status:
            if show:
                _fail(row, NO_ANSWER)
                return
            _end(row, J.UNCLEAR, NO_ANSWER)
            queue_show(row.server)
            return
        good = {A.SHOW: ("ok",), A.ADD: ("added", "unchanged"), A.REMOVE: ("removed", "unchanged")}[row.action]
        still = row.action == A.REMOVE and row.fingerprint in {line["fingerprint"] for line in answer.found or []}
        if answer.exit_code == 0 and still:  # also in a line that the server does not take away
            _fail(row, "not_managed")
        elif answer.exit_code == 0 and answer.status in good:
            _end(row, J.DONE)
        else:
            if answer.reason == "wrong_client" and row.action != A.ADD and _ask_by_next_name(row):
                return
            reason = answer.reason if answer.reason in _FROM_SERVER else CONFIG if answer.reason in _TO_CONFIG else ""
            _fail(row, reason or INTERNAL)
        if answer.found is not None:
            _keep(row, answer.found)


# --- the default worker's side ---------------------------------------------------------------------------------------


def _alert(row: ServerLoginJob) -> None:
    """A removal that is not known to be done. Closed by the next good removal of the same key there, or by adding it
    again. On an archived server an alert of its own (``GONE``): there, seen is enough, see ``tick``."""
    dedupe = f"{ALERT}:{row.server_id}:{row.fingerprint}"
    if row.state == J.DONE:
        # guard: unscoped-ok: system read: a change that was asked for later says more than this one
        later = ServerLoginJob.objects.filter(server=row.server_id, fingerprint=row.fingerprint)
        if not later.filter(created_at__gt=row.created_at).exclude(pk=row.pk).exists():
            alerts.resolve_alert(dedupe)
            alerts.resolve_alert(dedupe + GONE)
        return
    if row.action != A.REMOVE or row.reason in (REPLACED,):  # replaced: the newer change decides; an open alert stays
        return
    who = row.entry.name if row.entry else "somebody who is not on the list"
    what = "Open the server's page, read its keys again and remove the key once more."
    if _retired(row.server):
        dedupe += GONE
        what = (
            "The panel does not connect to an archived server. If the machine still runs, restore the server in the "
            "panel and remove the key again, or delete its line on the machine. If it is gone, mark this as seen."
        )
    alerts.open_alert(  # the same text until it is closed: the tick may say it again
        ALERT,
        Severity.CRITICAL,
        dedupe=dedupe,
        text=f"The SSH key of {who} ({row.fingerprint}) was to come off the server {row.server.label}, and that is not "
        f"done: this person may still be able to log in there. {what}",
        subject_type=Subject.SERVER,
        subject_id=row.server_id,
        audience=OWNERS,  # it names a person
        link=f"/servers/{row.server_id}",
    )


def _tell(pk) -> None:
    with transaction.atomic(), audit.batch():
        row = _lock(pk)
        if row is None or row.told_at is not None:
            return
        audit.record(
            "server_access.change_finished", actor=row.requested_by, target_type="server", target_id=row.server_id,
            details={"change": row.action, "fingerprint": row.fingerprint, "job_id": str(row.pk), "state": row.state,
                     "failure": row.reason},
        )  # fmt: skip
        _alert(row)
        row.told_at = timezone.now()
        row.save()


def _expire(pk, now) -> None:
    with transaction.atomic():
        row = _lock(pk)
        if row is None or row.state not in ServerLoginJob.ACTIVE or row.deadline > now:
            return
        if row.action != A.SHOW and row.state == J.RUNNING:
            _end(row, J.UNCLEAR, NO_ANSWER)
            queue_show(row.server)
        else:  # it never ran, or only read
            _fail(row, NO_ANSWER if row.action == A.SHOW else INTERNAL)


def _give_up(pk) -> None:
    with transaction.atomic():
        row = _lock(pk)
        if row is not None and row.state == J.UNCLEAR:
            _end(row, J.FAILED, NO_ANSWER)


def _read_again(row: ServerLoginJob, now) -> None:
    """More and more slowly, so that a server that is gone for good is not asked all day."""
    wait = max(REREAD, (now - row.finished_at) / 4)
    # guard: unscoped-ok: when this server was last asked
    asked = ServerLoginJob.objects.filter(server=row.server_id, action=A.SHOW, created_at__gt=now - wait)
    if not asked.exists():
        queue_show(row.server)


def tick(now=None) -> None:
    """Beat, every minute, on the default worker."""
    now = now or timezone.now()
    jobs = ServerLoginJob.objects  # guard: unscoped-ok: system sweep
    for pk in list(jobs.filter(state__in=ServerLoginJob.ACTIVE, deadline__lte=now).values_list("pk", flat=True)):
        _expire(pk, now)
    for row in jobs.filter(state=J.UNCLEAR).select_related("server__client", "entry"):
        if _retired(row.server):  # nobody can read it any more: it ends, and is told once
            _give_up(row.pk)
            continue
        _read_again(row, now)
        if row.finished_at <= now - UNCLEAR_LIMIT:
            _alert(row)
    alerts.resolve_seen(ADDED)  # an Owner has marked it seen: there is nothing else to wait for
    for dedupe in alerts.resolve_seen(ALERT, ending=GONE):  # the Owner was told that seen means handled
        alerts.resolve_alert(dedupe.removesuffix(GONE))
    ended = jobs.filter(state__in=(J.DONE, J.FAILED), told_at__isnull=True).exclude(action=A.SHOW)
    for pk in list(ended.order_by("finished_at").values_list("pk", flat=True)):
        _tell(pk)
