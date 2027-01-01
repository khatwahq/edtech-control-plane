"""Changing the contact details and payment numbers of a client's site from the panel (``deployments.site_settings``
reads them). Over the edtech-ops forced command ``client-config set`` (platform v1.4.3): the site's backend restarts,
so the site is away for under a minute, and the server puts the old values back by itself when the new ones fail.

**The request** (:func:`request_change`): only the changed keys, for the servers that were on the person's screen, on
the ``version`` they saw; ``clients.contact_edit`` and ``clients.payment_edit`` each for its own block; a new InstaPay
or wallet value typed twice; a fresh code (step-up ``clients.site_settings``). All or nothing: one refused server or
value, and nothing starts. Then one job per server.

**The job** (the ssh-worker): every check again, a fresh read, and only then the change. It stops, with the site
untouched, when a value that is being changed is no longer what the person saw (``changed_meanwhile``) or students are
in a timed exam and the person did not accept that (``open_timed_exams``). What the person did not change goes back to
the server exactly as the fresh read had it.

**A change that was cut off on the server** (``unfinished_change``): the file holds values that may not be in force.
Then a request names that one server and needs both permissions, and either finishes the change (no key) or corrects it.
Every value must still be what the person saw, because every one comes into force.

**No clear answer** (``unclear``): the panel never guesses. It reads the server again by itself, and that read decides
(:func:`settle`): done, not applied (only half an hour later: until then the server may still be at it), or still
unclear. Until it is settled or that time is over, no other change of the server is taken.

Every Owner is emailed when a payment value changed, and at once when it is not known whether it did. The values stand
in the job until it is settled, and never in a log line, audit entry, alert, mail or task argument: there only the field
names, and the last three characters of an InstaPay or wallet value."""

from __future__ import annotations

import re
import unicodedata
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone

from accounts import services as accounts
from audit import services as audit
from fleet import services as fleet
from fleet.models import Client, Server
from rbac import services as rbac

from . import prechecks
from . import site_settings as site
from .exceptions import CheckRefused, DeployInvalidFields, Forbidden, Invalid
from .models import SiteSettings, SiteSettingsJob

PURPOSE = "clients.site_settings"
SSH_SET = "remote.site_settings_jobs.change"
J, SET, SHOW = SiteSettingsJob.State, SiteSettingsJob.Action.SET, SiteSettingsJob.Action.SHOW
SET_LIMIT = timedelta(minutes=25)  # from the claim: a read, the 15 minutes of the change, and a margin
# A change whose connection broke can still be at work on the server, and a read then shows the old values: only a read
# asked for this long after says that it did not take effect. (New values are believed at once.)
MAY_STILL_RUN = timedelta(minutes=30)
READ_AGAIN, READ_AGAIN_FOR = timedelta(minutes=10), timedelta(hours=6)
BLOCKS = {"contact": site.CONTACT, "payment": site.PAYMENT}
PERMISSIONS = {"contact": site.CONTACT_EDIT, "payment": site.PAYMENT_EDIT}
TYPED_TWICE = ("instapay", "wallet")

# Why a change ended without the new values, beside the reasons of a read.
UNFINISHED, CHANGED, EXAMS = site.UNFINISHED, "changed_meanwhile", "open_timed_exams"
NOT_APPLIED, NOT_ALLOWED, ROLLED_BACK, ROLLBACK_FAILED = (
    "not_applied", "not_allowed", "rolled_back", "rollback_failed",
)  # fmt: skip
SERVER_SAID = {  # the server's reason -> ours; anything else is ``internal``
    "changed_meanwhile": CHANGED, "bad_value": "bad_value", "arabic_digits": "bad_value",
    "deploy_running": site.DEPLOY_RUNNING, "unfinished_deploy": "unfinished_deploy",
    "not_healthy_before": "not_healthy_before", "release_too_old": site.NOT_OFFERED, "config": site.CONFIG,
    "wrong_client": site.CONFIG, "not_root": site.CONFIG, "write_failed": "write_failed",
}  # fmt: skip
REASONS = (
    *site.REASONS, UNFINISHED, CHANGED, EXAMS, NOT_APPLIED, NOT_ALLOWED, ROLLED_BACK, ROLLBACK_FAILED, "bad_value",
    "unfinished_deploy", "not_healthy_before", "write_failed",
)  # fmt: skip


# --- the values, by the platform's own rules (backend/core/client_config.py and client_config_edit.py there) ---------

_PHONE = re.compile(r"\+?[0-9][0-9 ]{6,22}[0-9]")
_RULES = {
    "phone": (_PHONE, "A phone number: digits and spaces, 8 to 24 characters, with or without a + in front."),
    "whatsapp": (
        re.compile(r"\+[1-9][0-9 ]{6,21}[0-9]"),
        "The international number with + and the country code, like +20 100 000 0000.",
    ),
    "email": (re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)+"), "This is not an email address."),
    "address": (re.compile(r"[^\n\r<>]{1,200}"), "One line of at most 200 characters, without < and >."),
    "address_en": (re.compile(r"[^\n\r<>]{1,200}"), "One line of at most 200 characters, without < and >."),
}
_LIMITS = {"instapay": 200, "wallet": 200, "instructions": 1000}
_NUMBERS = ("phone", "whatsapp", "instapay", "wallet")
_DIGITS = {ord(c): str(n) for start in (0x0660, 0x06F0) for n, c in enumerate(map(chr, range(start, start + 10)))}
_HIDDEN_KINDS = {"Cc", "Cf", "Cs", "Co", "Zl", "Zp"}
_BLANK_LETTERS = "\u034f\u115f\u1160\u3164\uffa0"
_BREAKS = "\t\n\v\f\r\x1c\x1d\x1e\x85\u2028\u2029"  # never dropped in silence: two numbers would become one
_IN_TEXT = "\n\u200c\u200d"  # kept in the instructions: a line break, and two joiners that words and emoji need


def clean(name: str, value: str) -> str:
    """The value without what nobody sees (a number copied from WhatsApp often carries a direction mark), and with 0-9
    for Arabic digits in a number."""
    kept = _BREAKS
    if name == "instructions":
        kept += _IN_TEXT
        value = re.sub(f"[{_BREAKS[1:]}]", "\n", value.replace("\r\n", "\n")).replace("\t", " ")
    value = "".join(
        c for c in value
        if c in kept or (unicodedata.category(c) not in _HIDDEN_KINDS and c not in _BLANK_LETTERS)
    )  # fmt: skip
    return (value.translate(_DIGITS) if name in _NUMBERS else value).strip()


def problem(name: str, value: str) -> str:
    """What the platform would refuse about a cleaned value, in words; "" when it is good."""
    if name != "instructions" and any(c in _BREAKS for c in value):
        return "One line only: take out the line breaks and tabs."
    if name in _RULES:
        pattern, words = _RULES[name]
        return "" if not value or pattern.fullmatch(value) else words
    if len(value) > _LIMITS[name]:
        return f"At most {_LIMITS[name]} characters."
    if name in _NUMBERS and any(c.isdigit() and not c.isascii() for c in value):
        return "Use the digits 0-9."
    return ""


def _same(block: str, one, two) -> bool:
    """The site shows the same: an empty payment value and none are one thing, a contact's are two. Spaces around a
    value that somebody wrote into the file by hand do not count: the server takes them off when it writes."""
    one, two = (value.strip() if isinstance(value, str) else value for value in (one, two))
    return (one or None) == (two or None) if block == "payment" else one == two


def _equal(one: dict, two: dict, fields=None) -> bool:
    fields = [(block, name) for block, names in BLOCKS.items() for name in names] if fields is None else fields
    return all(_same(block, one[block][name], two[block][name]) for block, name in fields)


def _fields(changes: dict) -> list[tuple[str, str]]:
    return [(block, name) for block in BLOCKS for name in BLOCKS[block] if name in changes.get(block, {})]


def _ending(value) -> str:
    """The last three characters of a number, of an InstaPay address before its @: enough to recognise, not to pay."""
    value = (value or "").split("@")[0].strip()
    return value[-3:] if len(value) >= 6 else ""


def _endings(payment: dict) -> list[str]:
    return [f"{name}:{_ending(payment[name])}" for name in TYPED_TWICE if _ending(payment.get(name))]


def _checked(contact: dict, payment: dict, confirm: dict) -> dict:
    """The changed values, cleaned, by block; ``DeployInvalidFields`` names every field that is not good."""
    changes, wrong = {"contact": {}, "payment": {}}, {}
    for block, given in (("contact", contact), ("payment", payment)):
        for name, value in given.items():
            if name not in BLOCKS[block]:
                wrong[f"{block}.{name}"] = "Unknown field."
            elif value is None and block == "contact":
                changes[block][name] = None  # back to what was built into the site
            elif not isinstance(value, str):
                wrong[f"{block}.{name}"] = "Write a text."
            else:
                changes[block][name] = value = clean(name, value)
                if words := problem(name, value):
                    wrong[f"{block}.{name}"] = words
    for name in sorted(set(confirm) | set(TYPED_TWICE) & set(changes["payment"])):
        if name not in TYPED_TWICE or name not in payment:
            wrong[f"confirm_payment.{name}"] = "Unknown field."
        elif not isinstance(confirm.get(name), str):
            wrong[f"confirm_payment.{name}"] = "Type the new value a second time."
        elif name in changes["payment"] and clean(name, confirm[name]) != changes["payment"][name]:
            wrong[f"confirm_payment.{name}"] = "This is not the same as the value above."
    if wrong:
        raise DeployInvalidFields(wrong)
    return changes


# --- asking ----------------------------------------------------------------------------------------------------------


def _refuse(code: str, message: str, **extra):
    exc = CheckRefused(message, code)
    exc.extra = extra
    raise exc


def _need(permissions, blocks) -> None:
    for block in blocks:
        if PERMISSIONS[block] not in permissions:
            exc = Forbidden(f"You may not change the {block} details of this site.", "permission_denied")
            exc.extra = {"block": block}
            raise exc


def _lock_servers(client: Client, ids: list) -> list[Server]:
    """The named servers, locked in primary-key order, as deploys and deliveries lock them."""
    # guard: unscoped-ok: servers of a client the view found through for_user
    rows = Server.objects.select_for_update(no_key=True).filter(client=client, pk__in=ids, archived_at__isnull=True)
    found = list(rows.order_by("pk"))
    reachable = {server.pk for server in site.servers_of(client)}
    if {server.pk for server in found} & reachable != set(ids):
        raise DeployInvalidFields({"servers": "Choose servers of this client."})
    for server in found:
        server.client = client
    return found


def _check_free(client: Client, server: Server) -> None:
    name = {"server": str(server.pk)}
    # guard: unscoped-ok: whether another change of the locked server is under way
    if SiteSettingsJob.objects.filter(server=server, action=SET, state__in=SiteSettingsJob.ACTIVE).exists():
        _refuse("settings_job_running", "Another change of this server is under way. Wait until it ends.", **name)
    if _may_still_run(server):
        _refuse(
            "settings_job_running",
            "It is not known yet how the last change of this server ended, and it may still be at work. The panel "
            "finds out by itself, in 40 minutes at most.", **name,
        )  # fmt: skip
    try:
        prechecks.check_free(client, server)
    except CheckRefused:
        _refuse(
            "deployment_in_progress",
            "A deployment or another job of this server is under way. Try again when it has finished.", **name,
        )  # fmt: skip


def _may_still_run(server: Server) -> bool:
    """The last change that was sent is unclear, not settled and not old enough. One that a read since then found cut
    off has ended; and after that a newer change that ended (it finished or corrected this one) says how things are."""
    # guard: unscoped-ok: a system read of the changes of the locked server
    row = SiteSettingsJob.objects.filter(server=server, action=SET, sent=True).order_by("-created_at").first()
    if row is None or row.state != J.UNCLEAR or row.finished_at <= timezone.now() - MAY_STILL_RUN:
        return False
    # guard: unscoped-ok: what the panel last read from the same server
    kept = SiteSettings.objects.filter(server=server).first()
    if kept is None or not kept.unfinished or kept.last_read:
        return True
    return kept.read_at <= row.finished_at + timedelta(minutes=1)


@audit.refusals("client.site_settings_change_requested", target_type="client", target_arg="client")
def request_change(
    actor, client: Client, *, version: int, servers: list, contact: dict, payment: dict, confirm_payment: dict,
    accept_open_exams: bool = False, request=None,
) -> list[SiteSettingsJob]:  # fmt: skip
    """One job per named server (the module's text has the rules)."""
    changes = _checked(contact, payment, confirm_payment)
    ids = list(dict.fromkeys(servers))
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        blocks = [block for block in BLOCKS if changes[block]]
        if not blocks:
            _need(permissions, BLOCKS)  # finishing a cut-off change can bring either block into force
        _need(permissions, blocks)
        # guard: unscoped-ok: the client the view found through for_user, read again
        client = Client.objects.get(pk=client.pk)
        if client.status == Client.Status.ARCHIVED:
            _refuse("client_archived", "This client is archived.")
        targets = _lock_servers(client, ids)
        everyone = site.servers_of(client)
        stored = site.stored(client, everyone)
        now = site.version_of(everyone, stored)
        if version != now:
            _refuse("stale_version", "The values changed meanwhile: reload, look and save again.", version=now)
        cut_off = [server for server in targets if stored.get(server.pk) and stored[server.pk].unfinished]
        if cut_off:
            _need(permissions, BLOCKS)
            if len(targets) > 1:
                _refuse(
                    "unfinished_change", "An earlier change of this server was cut off: finish or correct it alone.",
                    server=str(cut_off[0].pk),
                )  # fmt: skip
        elif not blocks:
            raise Invalid("Nothing was changed.", "nothing_changed")
        for server in targets:
            row = stored.get(server.pk)
            if row is not None and row.last_read == site.NOT_OFFERED:
                _refuse("not_offered", "This server's release is too old for this.", server=str(server.pk))
            if row is None or row.read_at is None:
                _refuse("never_read", "The panel has not read this server's values yet.", server=str(server.pk))
            _check_free(client, server)
        rbac.require_session(actor, request)
        accounts.require_step_up(getattr(request, "staff_session", None), PURPOSE)
        made = [
            _create(actor, client, server, changes, stored[server.pk], accept_open_exams, cut_off=bool(cut_off))
            for server in targets
        ]
        audit.record(
            "client.site_settings_change_requested", actor=actor, target_type="client", target_id=client.pk,
            request=request,
            details={
                "job_ids": [str(row.pk) for row in made], "server_ids": [str(row.server_id) for row in made],
                "fields": made[0].fields, "endings": _endings(changes["payment"]),
                "accept_open_exams": accept_open_exams, "finishes": bool(cut_off),
            },
        )  # fmt: skip
        keys = [row.pk for row in made]
        transaction.on_commit(lambda: [site.send(SSH_SET, pk) for pk in keys])
    return made


def _create(actor, client, server, changes, row: SiteSettings, accept: bool, *, cut_off: bool) -> SiteSettingsJob:
    try:
        with transaction.atomic():
            return SiteSettingsJob.objects.create(  # guard: unscoped-ok: system write under the server's lock
                server=server, client=client, action=SET, requested_by=actor,
                deadline=timezone.now() + site.QUEUE_LIMIT, changes=changes,
                seen={"contact": row.contact, "payment": row.payment},
                fields=[f"{block}.{name}" for block, name in _fields(changes)], accept_open_exams=accept,
                on_unfinished=cut_off,
            )  # fmt: skip
    except IntegrityError:
        _refuse("settings_job_running", "Another change of this server is under way.", server=str(server.pk))


def _forget(row: SiteSettingsJob) -> None:
    """A newer change is sent: the values that an older, unclear one still held can no longer be told apart from it."""
    # guard: unscoped-ok: system write about the job's own server
    SiteSettingsJob.objects.filter(server_id=row.server_id, action=SET, state=J.UNCLEAR).update(
        changes=None, seen=None, request=None, updated_at=timezone.now()
    )


# --- the ssh-worker's side -------------------------------------------------------------------------------------------


def claim(job_id) -> site.Claim | None:
    """The ssh-worker takes the job once, and every check runs again. A failed one ends the job; nothing was sent."""
    with transaction.atomic():
        # guard: unscoped-ok: the task's own job, to lock its server first (the lock order of every server job)
        server_id = SiteSettingsJob.objects.filter(pk=job_id, action=SET).values_list("server_id", flat=True).first()
        if server_id is None:
            return None
        # guard: unscoped-ok: the same job's server, locked
        server = Server.objects.select_for_update(no_key=True).get(pk=server_id)
        row = site.lock(job_id)
        if row is None or row.state != J.QUEUED:
            return None
        client, reason = row.client, ""
        if server.client_id != client.pk or client.status == Client.Status.ARCHIVED:
            reason = site.INTERNAL
        elif not _still_allowed(row):
            reason = NOT_ALLOWED
        else:
            try:
                prechecks.check_channel(client, server)
            except CheckRefused as exc:
                reason = site.reason_of(exc.code)
            else:
                try:
                    prechecks.check_free(client, server, settings_job=row.pk)
                except CheckRefused:
                    reason = site.DEPLOY_RUNNING
        if reason:
            _finish(row, J.FAILED, reason)
            return None
        row.state, row.deadline = J.RUNNING, timezone.now() + SET_LIMIT
        row.save()
        return site.Claim(row.pk, row.server_id)


def _still_allowed(row: SiteSettingsJob) -> bool:
    held = rbac.effective_permissions(row.requested_by)
    blocks = BLOCKS if row.on_unfinished else [block for block in BLOCKS if row.changes[block]]
    return row.requested_by.is_active and all(PERMISSIONS[block] in held for block in blocks)


def prepare(job_id, outcome, *, refusal: str = "") -> bool:
    """What the fresh read returned. True: the whole request stands in the job, ready to be sent. False: the job ended
    here, and the site was not touched."""
    with transaction.atomic():
        row = site.lock(job_id)
        if row is None or row.state != J.RUNNING or row.sent:
            return False
        if row.server.client_id != row.client_id:  # moved while it was read: nothing about it is this client's any more
            _finish(row, J.FAILED, site.INTERNAL)
            return False
        answer, reason = site.understand(row, outcome, refusal, action=SHOW)
        if reason:
            site.read_failed(row, reason)
            _finish(row, J.FAILED, reason)
            return False
        site.keep(row, answer)
        settle(row)  # an older change whose end was not known
        now = {"contact": answer.contact, "payment": answer.payment}
        unfinished = answer.reason == UNFINISHED
        if unfinished and not row.on_unfinished:
            _finish(row, J.FAILED, UNFINISHED)
            return False
        if not _equal(now, row.seen, None if row.on_unfinished else _fields(row.changes)):
            _finish(row, J.FAILED, CHANGED)
            return False
        wanted = {block: {**now[block], **row.changes[block]} for block in BLOCKS}
        if _equal(wanted, now) and not unfinished:
            _finish(row, J.DONE, result="unchanged")
            return False
        if answer.open_timed_exams != 0 and not row.accept_open_exams:
            _finish(row, J.FAILED, EXAMS)
            return False
        row.request, row.expect_sha256, row.seen = wanted, answer.sha256, now
        _forget(row)
        row.sent = True  # from here on, silence is ``unclear`` and never "nothing happened"
        row.save()
        return True


def record(job_id, outcome, *, refusal: str = "") -> None:
    """What the change returned. ``refusal``: the worker's own code when no session ran; ``worker_error`` may have come
    after the request had gone out."""
    with transaction.atomic():
        row = site.lock(job_id)
        if row is None or row.state != J.RUNNING or not row.sent:
            return
        if outcome is None and refusal != "worker_error":
            _finish(row, J.FAILED, site.reason_of(refusal))
            return
        if outcome is not None and not outcome.lost and outcome.exit_status == site.DISPATCH_REJECTED:
            _finish(row, J.FAILED, site.NOT_OFFERED)
            return
        answer = None if outcome is None or outcome.lost else site.parse_answer(outcome.lines, SET, str(row.pk))
        if answer is None or answer.exit_code != outcome.exit_status:
            _unclear(row)
            return
        if answer.contact is not None and answer.status in ("updated", "unchanged", ROLLED_BACK):
            site.keep(row, answer, unfinished=False)
        if answer.status in ("updated", "unchanged") and answer.exit_code == 0:
            held = {"contact": answer.contact, "payment": answer.payment}
            if answer.contact is None or not _equal(held, row.request):
                _unclear(row)  # it says done and shows other values: a fresh read decides
                return
            _finish(row, J.DONE, result=answer.status if row.fields or answer.status == "unchanged" else "finished")
        elif answer.status in (ROLLED_BACK, ROLLBACK_FAILED):
            _finish(row, J.FAILED, answer.status)
            _read_again(row)
        elif answer.status in ("refused", "busy", "failed"):
            _finish(row, J.FAILED, SERVER_SAID.get(answer.reason, site.INTERNAL), field=answer.field)
            _read_again(row)
        else:
            _unclear(row)


def _unclear(row: SiteSettingsJob) -> None:
    _finish(row, J.UNCLEAR, site.NO_ANSWER)
    _read_again(row)


def _read_again(row: SiteSettingsJob) -> None:
    site.queue_show(row.server, row.client, None)


def _finish(row: SiteSettingsJob, state: str, reason: str = "", *, result: str = "", field: str = "") -> None:
    """Ends the job, and tells: the audit entry, the alert and, for a payment value, the mail to every Owner."""
    was_unclear = row.state == J.UNCLEAR
    row.state, row.reason, row.result, row.field = state, reason, result, field
    row.finished_at, row.deadline = timezone.now(), None
    applied = state == J.DONE and result in ("updated", "finished")
    if applied:
        # guard: unscoped-ok: system write: who changed the values of the job's server
        SiteSettings.objects.filter(server_id=row.server_id, client_id=row.client_id).update(
            changed_at=row.finished_at, changed_by=row.requested_by, updated_at=row.finished_at
        )
    _tell(row, applied=applied, was_unclear=was_unclear)
    if state != J.UNCLEAR:  # settled: the values are in ``SiteSettings``; the job needs them no more
        row.changes = row.seen = row.request = None
    row.save()


def _tell(row: SiteSettingsJob, *, applied: bool, was_unclear: bool) -> None:
    label, client = row.server.label, row.client.name
    money = row.on_unfinished or any(name.startswith("payment.") for name in row.fields)
    endings = _endings(row.request["payment"]) if row.request else []
    alert = ""
    if row.reason == ROLLBACK_FAILED:
        alert = (
            f"The site of {client} (server {label}) may be down: new contact or payment values did not work, and going "
            "back failed too. Somebody must log in to the server now."
        )
    elif row.state == J.UNCLEAR:
        alert = (
            f"It is not known whether new contact or payment values are in force on the site of {client} (server "
            f"{label}). The panel reads the server again by itself. Open the client's contact and payment details."
        )
    owners = None
    if money and (applied or row.state == J.UNCLEAR or was_unclear or row.reason == ROLLBACK_FAILED):
        owners = _mail(row, label, client, endings, applied=applied)
    fleet.ssh_event(
        "server.site_settings_finished",
        actor=audit.SYSTEM,
        server_id=row.server_id,
        details={
            "job_id": str(row.pk), "state": row.state, "result": row.result, "failure": row.reason,
            "field": row.field, "fields": row.fields, "endings": endings,
        },
        alert_text=alert,
        owners=owners,
    )  # fmt: skip


def _mail(row: SiteSettingsJob, label: str, client: str, endings: list[str], *, applied: bool) -> tuple[str, str]:
    who = row.requested_by.email
    names = ", ".join(name.removeprefix("payment.") for name in row.fields if name.startswith("payment."))
    what = (
        f"Changed: {names}." if names else "An earlier change that was cut off was finished; all its values count now."
    )
    ends = "".join(f"\n{entry.split(':')[0]} ends in {entry.split(':')[1]}" for entry in endings)
    if applied:
        subject = f"Payment details changed on the site of {client}"
        first = f"{who} changed the payment details that students see on the site of {client} (server {label})."
        last = "If you did not expect this, open the client in the panel now and check the numbers."
    elif row.state == J.UNCLEAR:
        subject = f"Payment details NOT CONFIRMED on the site of {client}"
        first = (
            f"{who} sent new payment details to the site of {client} (server {label}), and no clear answer came back."
        )
        last = (
            "Students may see the new numbers or the old ones. The panel reads the server again and tells you, within "
            "the hour if it can reach it."
        )
    elif row.reason == ROLLBACK_FAILED:
        subject = f"The site of {client} may be down after a change of payment details"
        first = (
            f"New payment details that {who} sent to the site of {client} (server {label}) did not work, and going "
            "back to the old ones failed too."
        )
        last = "Somebody must log in to the server now. Nothing more happens by itself."
    else:
        subject = f"Payment details NOT changed on the site of {client}"
        first = f"The change that {who} sent to the site of {client} (server {label}) did not take effect."
        what, ends = "The site has the values it had before.", ""
        last = "Nothing more happens by itself."
    return subject, f"{first}\n\n{what}{ends}\n\n{last}"


# --- afterwards ------------------------------------------------------------------------------------------------------


def settle(show: SiteSettingsJob) -> None:
    """A read was understood and kept: does it say how the newest change that was sent ended?"""
    # guard: unscoped-ok: a system read of the changes of the job's own server
    sent = SiteSettingsJob.objects.filter(server_id=show.server_id, action=SET, sent=True)
    newest = sent.order_by("-created_at").first()
    if newest is None or newest.state != J.UNCLEAR or newest.client_id != show.client_id:
        return
    row = site.lock(newest.pk)
    if row is None or row.state != J.UNCLEAR or row.request is None:
        return
    # guard: unscoped-ok: what the read just kept
    kept = SiteSettings.objects.get(server_id=show.server_id)
    if kept.unfinished:
        return  # the new values may stand in the file and not on the site: a person finishes or corrects it
    now = {"contact": kept.contact, "payment": kept.payment}
    if _equal(now, row.request):
        _finish(row, J.DONE, result="updated" if row.fields else "finished")
    elif _equal(now, row.seen) and show.created_at >= row.finished_at + MAY_STILL_RUN:
        _finish(row, J.FAILED, NOT_APPLIED)


def tick(now=None) -> int:
    """Beat, every minute: a change past its deadline ends (``unclear`` once it was sent), and a server whose last
    change is unclear is read again every ten minutes, for six hours."""
    now = now or timezone.now()
    done = 0
    # guard: unscoped-ok: system sweep over the changes past their deadline
    late = SiteSettingsJob.objects.filter(action=SET, state__in=SiteSettingsJob.ACTIVE, deadline__lte=now)
    for pk in list(late.values_list("pk", flat=True)):
        with transaction.atomic():
            row = site.lock(pk)
            if row is None or row.state not in SiteSettingsJob.ACTIVE or row.deadline > now:  # claimed meanwhile
                continue
            if row.sent:
                _unclear(row)
            else:
                _finish(row, J.FAILED, site.UNREACHABLE)
            done += 1
    # guard: unscoped-ok: system sweep over the changes whose end is not known
    unclear = SiteSettingsJob.objects.filter(action=SET, state=J.UNCLEAR, finished_at__gte=now - READ_AGAIN_FOR)
    for row in list(unclear.exclude(request=None).select_related("server", "client")):
        # guard: unscoped-ok: when the server was last asked
        reads = SiteSettingsJob.objects.filter(server_id=row.server_id, action=SHOW)
        if not reads.filter(created_at__gt=now - READ_AGAIN).exists() and row.server.client_id == row.client_id:
            with transaction.atomic():
                _read_again(row)
    return done
