"""Alerts and their delivery (design/phase-3.md §6.1, decision 12; ARCHITECTURE.md §6).

**Raising and clearing.** The code that watches a condition calls ``open_alert`` each time it sees it and
``resolve_alert`` when it clears; it decides the severity. At most one alert is open per ``dedupe`` value: a condition
seen again only moves ``last_seen_at`` (no new message), and one seen at a higher severity is **escalated** (severity
raised, messages for the new severity). Severity never goes down while the alert is open.

**Channels.** In-app: the alert rows (``GET /api/alerts/``). Email: every alert, to each active staff user who may
read alerts. Telegram: critical alerts only, to the one configured chat. A resolve message goes on the same channels.
An alert with an **audience** (a permission, ``models.AUDIENCES``; design/finance.md §7.4) is shown in-app and emailed
only to its holders (``models.AUDIENCE_HOLDERS``) and to Owners, never to the other alert readers, and never sent to
Telegram: the chat is shared and no permission can narrow it (whether finance alerts may go there is FQ11, the owner's).
An alert for **Owners** (``models.OWNERS``, the suspension proposal; design/finance.md §5) is shown and emailed to
Owners only: no permission reaches it, and it is never sent to Telegram.
Each message is a ``Notification`` outbox row written in the transaction that opened, escalated or resolved the alert,
so a rolled-back change sends nothing and a committed one cannot lose its message.

**News** (``tell``): a message that a piece of work finished well. It is in-app only, in the inbox: no email, no
Telegram, and no reader of open alerts sees it (``models.Alert.message``).

**Delivery** (``deliver``, in the worker): the row is claimed with ``FOR UPDATE SKIP LOCKED``, so the task queued
after the commit and the one-minute sweep (``deliver_due``) never send it twice. A failed attempt is retried with
backoff (1, 2, 4 ... minutes, at most 30) up to ``MAX_ATTEMPTS``; then the row is ``failed``, logged at ERROR and
audited. A channel that fails ``CHANNEL_ALERT_AFTER`` times in a row for one message opens a critical alert of its
own (``notifications.channel_failing``): it shows in-app and goes out on the other channel. The next message that
gets through on that channel resolves it. An email to a user who has meanwhile been deactivated or lost the alert
permissions is cancelled, not sent.

**Not a secret, never personal data.** Texts are the callers'; they name the condition and the server or client only.
Nothing here logs a body or puts a recipient's address in the database (the row keeps the user's id).

Lock order (DEVELOPMENT.md, step 2d): the one ``Notification`` row being delivered, then ``Alert`` rows; an
acknowledgement takes the actor's account row first (step 1), then the alert, then the session (step 3). Audit events
are recorded last (``audit.batch``).
"""

from __future__ import annotations

import logging
import re
from datetime import timedelta
from typing import Any

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.db import IntegrityError, transaction
from django.db.models import Case, Count, IntegerField, Q, Value, When
from django.utils import timezone

from accounts.models import StaffUser
from audit import services as audit
from core.email import staff_html
from core.querysets import ALL
from rbac import services as rbac

from . import telegram
from .exceptions import Conflict, Forbidden, NotFound, StaleVersion, VersionRequired
from .models import (
    ALERT_READERS,
    ALL_AUDIENCES,
    AUDIENCE_HOLDERS,
    AUDIENCE_READERS,
    KIND_PATTERN,
    LINK_PATTERN,
    MAX_BODY,
    MAX_TEXT,
    OWNERS,
    RANK,
    Alert,
    Notification,
    Severity,
    Subject,
)

logger = logging.getLogger(__name__)
SYSTEM = audit.SYSTEM
MAX_ATTEMPTS = 24  # about ten hours of retries
CHANNEL_ALERT_AFTER = 3  # failed attempts of one message before its channel is reported as failing
BACKOFF_CAP = timedelta(minutes=30)
SWEEP_LIMIT = 100
CHANNEL_FAILING = "notifications.channel_failing"
_KIND = re.compile(KIND_PATTERN)
_LINK = re.compile(LINK_PATTERN)
_E = Notification.Error
FINAL_AT_ONCE = {_E.NOT_CONFIGURED}  # retrying cannot help: fail now (production refuses to start without it)


class ChannelError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


# --- who is told -------------------------------------------------------------------------------------------------


def can_read_alerts(user) -> bool:
    return any(rbac.has_permission(user, key, ALL) for key in ALERT_READERS)


def may_receive(user, alert: Alert) -> bool:
    """Whether ``user`` may see ``alert`` and get its messages: an alert reader, or for an alert with an audience, a
    holder of that permission or an Owner (whatever their alert permissions); for an Owners' alert, an Owner only.
    An audience this release does not know (a newer one wrote it, before a rollback) is for Owners, never an error."""
    if alert.audience == OWNERS:
        return rbac.is_owner(user)
    if alert.audience:
        return rbac.is_owner(user) or any(
            rbac.has_permission(user, key, ALL) for key in AUDIENCE_HOLDERS.get(alert.audience, ())
        )
    return can_read_alerts(user)


def _readers(alert: Alert) -> list[StaffUser]:
    # guard: unscoped-ok: the recipients of an alert email, chosen by permission below; nothing is shown to a user
    users = StaffUser.objects.filter(is_active=True, activated_at__isnull=False).order_by("pk")
    return [user for user in users if may_receive(user, alert)]


def _channels(alert: Alert) -> list[str]:
    channels = [Notification.Channel.EMAIL]
    if alert.severity == Severity.CRITICAL and not alert.audience:
        channels.append(Notification.Channel.TELEGRAM)
    return channels


# --- queueing -------------------------------------------------------------------------------------------------------


def _subject_line(alert: Alert, event: str) -> str:
    label = {"opened": "", "escalated": "now ", "resolved": "resolved: "}[event]
    return f"[{alert.severity.upper()}] {label}{alert.text}"[:200]


def _body(alert: Alert, event: str) -> str:
    what = {
        "opened": "An alert was opened.",
        "escalated": f"An open alert was raised to {alert.severity}.",
        "resolved": "This alert has cleared.",
    }[event]
    lines = [what, "", alert.text, "", f"Kind: {alert.kind}", f"Opened: {alert.opened_at:%Y-%m-%d %H:%M %Z}"]
    lines += ["", f"See it in the panel: {settings.PUBLIC_BASE_URL}{alert.link or '/alerts'}"]
    return "\n".join(lines)[:MAX_BODY]


def _queue(alert: Alert, event: str) -> None:
    rows = []
    for channel in _channels(alert):
        recipients: list[Any] = _readers(alert) if channel == Notification.Channel.EMAIL else [None]
        rows += [
            Notification(
                alert=alert,
                event=event,
                severity=alert.severity,
                channel=channel,
                recipient=recipient,
                subject=_subject_line(alert, event),
                body=_body(alert, event),
            )
            for recipient in recipients
        ]
    # A row that already exists (the same alert, event, severity, channel and recipient) is skipped: no duplicate.
    created = Notification.objects.bulk_create(rows, ignore_conflicts=True)
    _kick([row.pk for row in created])


def _kick(ids: list) -> None:
    """After the commit, ask the worker to deliver now. If the broker is down the sweep delivers them within a
    minute: the rows are already committed."""

    def run():
        from . import tasks

        for pk in ids:
            try:
                tasks.deliver.delay(str(pk))
            except Exception:  # the broker is unreachable: deliver_due picks the row up
                logger.warning("could not queue delivery of notification %s; the sweep will send it", pk)

    if ids:
        transaction.on_commit(run)


def _clean(
    kind: str, severity: str, subject_type: str, subject_id, text: str, audience: str = "", link: str = ""
) -> str:
    if audience not in ("", *ALL_AUDIENCES):
        raise ValueError(f"unknown alert audience {audience!r}")
    if link and not _LINK.fullmatch(link):
        raise ValueError("an alert's link is a path of the panel, like '/finance/conflicts/<id>'")
    if not isinstance(kind, str) or len(kind) > 64 or not _KIND.fullmatch(kind):
        raise ValueError("an alert kind looks like 'area.condition'")
    if severity not in Severity.values:
        raise ValueError(f"unknown severity {severity!r}")
    if subject_type not in Subject.values or (subject_type == Subject.PANEL) != (subject_id is None):
        raise ValueError("a panel alert has no subject id; a server or client alert has one")
    text = " ".join(str(text or "").split())
    if not text:
        raise ValueError("an alert needs a text")
    return text[:MAX_TEXT]


def default_dedupe(kind: str, subject_type: str, subject_id=None) -> str:
    return f"{kind}:{subject_type}:{subject_id or '-'}"


def open_alert(
    kind: str,
    severity: str,
    *,
    subject_type: str,
    subject_id=None,
    text: str,
    dedupe: str | None = None,
    audience: str = "",
    link: str = "",
) -> Alert:
    """Opens the alert, or records that its condition was seen again (and escalates it if ``severity`` is higher).
    Idempotent and safe under concurrency: two callers opening the same ``dedupe`` at once get one alert and one set
    of messages. Runs in the caller's transaction when there is one. ``audience``: a permission of
    ``models.AUDIENCES`` when only its holders and Owners may see the alert, or ``models.OWNERS`` for Owners alone
    (kept from the first opening). ``link``: a
    path of the panel where the condition is handled, shown with the alert and in its messages (kept from the first
    opening too)."""
    text = _clean(kind, severity, subject_type, subject_id, text, audience, link)
    dedupe = (dedupe or default_dedupe(kind, subject_type, subject_id))[:200]
    with transaction.atomic(), audit.batch():
        alert = _locked_open(dedupe)
        if alert is None:
            try:
                with transaction.atomic():  # a savepoint: a concurrent open of the same dedupe wins the unique index
                    # guard: unscoped-ok: system write; the alert is raised by the code that watches the condition
                    alert = Alert.objects.create(
                        kind=kind,
                        severity=severity,
                        subject_type=subject_type,
                        subject_id=subject_id,
                        dedupe=dedupe,
                        text=text,
                        audience=audience,
                        link=link,
                    )
            except IntegrityError:
                alert = _locked_open(dedupe)  # the other one committed first: this is a repeat of it
                if alert is None:
                    raise
            else:
                _queue(alert, Notification.Event.OPENED)
                _record("alert.opened", alert)
                return alert
        alert.last_seen_at = timezone.now()
        alert.times_seen += 1
        fields = ["last_seen_at", "times_seen", "updated_at"]
        escalated = RANK[severity] > RANK[alert.severity]
        if escalated:
            alert.severity, alert.text = severity, text
            alert.version += 1
            alert.revision += 1  # unread again in every inbox (notifications.inbox)
            alert.escalated_at = alert.last_seen_at
            fields += ["severity", "text", "version", "revision", "escalated_at"]
        alert.save(update_fields=fields)
        if escalated:
            _queue(alert, Notification.Event.ESCALATED)
            _record("alert.escalated", alert)
    return alert


def say_alert(kind: str, severity: str, *, dedupe: str, text: str, subject_type: str, subject_id=None, link="") -> None:
    """For a condition that is looked at again and again and can change what it says: opens the alert, leaves one that
    says the same as it is, and closes one that says something else for a new one, so that its readers are told."""
    clean = _clean(kind, severity, subject_type, subject_id, text, link=link)
    with transaction.atomic(), audit.batch():
        alert = _locked_open(dedupe)
        if alert is not None:
            if (alert.severity, alert.text) == (severity, clean):
                return
            resolve_alert(dedupe)
        open_alert(
            kind, severity, subject_type=subject_type, subject_id=subject_id, text=text, dedupe=dedupe, link=link
        )


def open_subjects(kind: str) -> set:
    """The subjects of the open alerts of ``kind``, for the code that watches the condition."""
    # guard: unscoped-ok: a system read: ids alone
    rows = Alert.objects.filter(kind=kind, resolved_at__isnull=True)
    return set(rows.values_list("subject_id", flat=True)) - {None}


def resolve_alert(dedupe: str) -> Alert | None:
    """Closes the open alert of ``dedupe`` (None if there is none) and sends the resolve messages."""
    with transaction.atomic(), audit.batch():
        alert = _locked_open(dedupe)
        if alert is None:
            return None
        alert.resolved_at = timezone.now()
        alert.version += 1
        alert.save(update_fields=["resolved_at", "version", "updated_at"])
        _queue(alert, Notification.Event.RESOLVED)
        _record("alert.resolved", alert)
    return alert


def tell(kind: str, *, subject_type: str, subject_id=None, text: str, dedupe: str, link: str = "") -> Alert | None:
    """Writes the news that a piece of work finished well into the inbox of every alert reader: no problem, no email, no
    Telegram. Once per ``dedupe`` for good, so name the piece of work in it; a repeat, also at the same moment, writes
    nothing. **Never raises**: in the caller's transaction it runs in a savepoint, so a message that cannot be written
    is logged and the work it is about stands. Returns the new message, or None."""
    try:
        with transaction.atomic(), audit.batch():
            text = _clean(kind, Severity.INFO, subject_type, subject_id, text, link=link)
            now = timezone.now()
            # guard: unscoped-ok: system write; the news is raised by the code that did the work
            alert, created = Alert.objects.get_or_create(
                dedupe=dedupe,
                message=True,
                defaults={
                    "kind": kind,
                    "severity": Severity.INFO,
                    "subject_type": subject_type,
                    "subject_id": subject_id,
                    "text": text,
                    "link": link,
                    "opened_at": now,
                    "last_seen_at": now,
                    "resolved_at": now,
                },
            )
            if not created:
                return None
            details = {"kind": kind, "subject_type": str(subject_type)}
            if subject_id is not None:
                details["subject_id"] = str(subject_id)
            audit.record("notification.told", actor=SYSTEM, target_type="alert", target_id=alert.pk, details=details)
            return alert
    except Exception:
        logger.exception("could not write the inbox message %s", dedupe)
        return None


def told(dedupes) -> set[str]:
    """Those of ``dedupes`` that ``tell`` has written already."""
    # guard: unscoped-ok: a system read of the messages' own names
    return set(Alert.objects.filter(message=True, dedupe__in=list(dedupes)).values_list("dedupe", flat=True))


def _locked_open(dedupe: str) -> Alert | None:
    # guard: unscoped-ok: system path; the one open alert of this dedupe value, locked (lock order step 2d)
    return Alert.objects.select_for_update(no_key=True).filter(dedupe=dedupe, resolved_at__isnull=True).first()


def _record(action: str, alert: Alert, actor=SYSTEM, request=None) -> None:
    details: dict[str, Any] = {"kind": alert.kind, "severity": alert.severity, "subject_type": alert.subject_type}
    if alert.subject_id is not None:
        details["subject_id"] = str(alert.subject_id)
    if action == "alert.acknowledged":
        details = {"kind": alert.kind, "severity": alert.severity}
    audit.record(action, actor=actor, target_type="alert", target_id=alert.pk, request=request, details=details)


def send_message(severity: str, subject: str, body: str, *, dedupe: str = "") -> Notification | None:
    """A Telegram message that is not an alert (a host-command notice, the audit anchor). With ``dedupe`` it is
    queued once: None when it already was. Same outbox, retries and failure reporting as alert messages."""
    if severity not in Severity.values:
        raise ValueError(f"unknown severity {severity!r}")
    with transaction.atomic():
        try:
            with transaction.atomic():
                # guard: unscoped-ok: system write of an outbox row
                row = Notification.objects.create(
                    event=Notification.Event.MESSAGE,
                    severity=severity,
                    channel=Notification.Channel.TELEGRAM,
                    dedupe=dedupe[:200],
                    subject=" ".join(subject.split())[:200],
                    body=body[:MAX_BODY],
                )
        except IntegrityError:
            if not dedupe:
                raise
            return None
        _kick([row.pk])
    return row


_SEQ = re.compile(r"^seq=([0-9]+) ")


def queue_audit_anchor(now=None) -> Notification | None:
    """Beat, daily: the audit chain head (``audit_anchor``'s line) to Telegram, so a copy lives off the server
    (SECURITY_AND_PERMISSIONS.md §7). Once per day: a second run that day queues nothing."""
    now = now or timezone.now()
    with transaction.atomic(), audit.batch():
        line = audit.anchor_line()
        row = send_message(
            Severity.INFO,
            "Audit anchor",
            f"Control plane audit anchor (store it; never replace older ones):\n{line}",
            dedupe=f"audit.anchor:{now:%Y-%m-%d}",
        )
        if row is not None:
            match = _SEQ.match(line)
            audit.record(
                "audit.anchor_queued",
                actor=SYSTEM,
                target_type="notification",
                target_id=row.pk,
                details={"seq": int(match.group(1)) if match else None},
            )
    return row


TEST_DEDUPE = "notifications.test"
TEST_LABEL = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")


def queue_test_messages(recipient: StaffUser, label: str) -> list[tuple[Notification, bool]]:
    """One test message on each channel (deploy/RUNBOOK.md step 14, the ``send_test_messages`` host command):
    Telegram to the configured chat, email to ``recipient`` (an active, activated staff user). Idempotent per
    ``label``: a second call with the same label queues nothing new and returns the rows of the first, so running the
    command again never sends twice. Returns (row, queued now) per channel, Telegram first. The rows go through the
    outbox like any message (retries, failure reporting); the caller may deliver them at once with ``deliver``.
    Audited once, when something is queued (actor ``host``): the channels only, never an address or a text."""
    if not isinstance(label, str) or not TEST_LABEL.fullmatch(label):
        raise ValueError("a test label is 1-32 lower-case letters, digits or dashes")
    if not recipient.is_active or recipient.activated_at is None:
        raise ValueError("the recipient must be an active, activated staff user")
    body = (
        f"Test message from the control plane at {settings.PUBLIC_BASE_URL} ({label}).\n"
        "If you can read this, this channel works. Nothing else to do."
    )
    wanted = [
        (Notification.Channel.TELEGRAM, None, f"{TEST_DEDUPE}:{label}:telegram"),
        (Notification.Channel.EMAIL, recipient, f"{TEST_DEDUPE}:{label}:email:{recipient.pk}"),
    ]
    rows: list[tuple[Notification, bool]] = []
    with transaction.atomic(), audit.batch():
        for channel, user, dedupe in wanted:
            # guard: unscoped-ok: host command; the one outbox row of this test label and channel
            existing = Notification.objects.filter(dedupe=dedupe).first()
            if existing is not None:
                rows.append((existing, False))
                continue
            try:
                with transaction.atomic():
                    # guard: unscoped-ok: host command; a system write of an outbox row
                    row = Notification.objects.create(
                        event=Notification.Event.MESSAGE,
                        severity=Severity.INFO,
                        channel=channel,
                        recipient=user,
                        dedupe=dedupe,
                        subject="Test message",
                        body=body,
                    )
            except IntegrityError:  # the same label queued at the same moment by another run
                # guard: unscoped-ok: host command; the row the other run wrote
                rows.append((Notification.objects.get(dedupe=dedupe), False))
            else:
                rows.append((row, True))
        queued = [str(row.channel) for row, new in rows if new]
        if queued:
            audit.record("notification.test_queued", actor=audit.HOST, details={"channels": queued})
    return rows


# --- acknowledging --------------------------------------------------------------------------------------------------


@audit.refusals("alert.acknowledged", target_type="alert", target_arg="alert")
def acknowledge(actor, alert: Alert, *, version: int | None, request=None) -> Alert:
    """Records that ``actor`` has seen the alert. It silences nothing: the alert stays open until its condition
    clears, and a later escalation is sent as usual."""
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        if "alerts.ack" not in permissions:
            raise Forbidden("You need the alerts.ack permission.", "permission_denied")
        # guard: unscoped-ok: the alert the view found through for_user, locked (lock order step 2d)
        alert = Alert.objects.select_for_update(no_key=True).filter(pk=alert.pk).first()
        if alert is None or not may_receive(actor, alert):
            raise NotFound("This alert no longer exists.", "not_found")
        if version is None:
            raise VersionRequired("Name the version this change was made on.", "version_required")
        if version != alert.version:
            raise StaleVersion
        if alert.resolved_at is not None:
            raise Conflict("This alert has already cleared.", "alert_resolved")
        if alert.acknowledged_at is not None:
            raise Conflict("This alert is already acknowledged.", "already_acknowledged")
        rbac.require_session(actor, request)
        alert.acknowledged_by, alert.acknowledged_at = actor, timezone.now()
        alert.version += 1
        alert.save(update_fields=["acknowledged_by", "acknowledged_at", "version", "updated_at"])
        _record("alert.acknowledged", alert, actor=actor, request=request)
    return alert


def resolve_seen(kind: str, *, ending: str = "") -> list[str]:
    """Closes the alerts of ``kind`` that somebody has marked seen: for a kind that only asks to be looked at.
    ``ending``: only those whose dedupe key ends with it. Answers with their keys."""
    # guard: unscoped-ok: a system sweep by the code that raises the kind
    seen = Alert.objects.filter(kind=kind, resolved_at__isnull=True, acknowledged_at__isnull=False)
    keys = list(seen.filter(dedupe__endswith=ending).values_list("dedupe", flat=True))
    for dedupe in keys:
        resolve_alert(dedupe)
    return keys


# --- delivery -------------------------------------------------------------------------------------------------------


def backoff(attempts: int) -> timedelta:
    return min(timedelta(minutes=2 ** max(attempts - 1, 0)), BACKOFF_CAP)


def _blocked(row: Notification) -> str | None:
    """Why an email may not go to its recipient any more, or None."""
    user = row.recipient
    if user is None or not user.is_active or user.activated_at is None:
        return _E.RECIPIENT_INACTIVE
    if row.alert_id is not None and not may_receive(user, row.alert):
        return _E.NO_PERMISSION
    return None


def _send(row: Notification) -> None:
    if row.channel == Notification.Channel.TELEGRAM:
        try:
            message = row.body if row.event == Notification.Event.MESSAGE else f"{row.subject}\n\n{row.body}"
            telegram.send(message)
        except telegram.SendError as exc:
            raise ChannelError(exc.code) from None
        return
    # built before the try: a rendering bug is not an SMTP outage (no "email down" alert for it)
    message = EmailMultiAlternatives(
        f"[Control Plane] {row.subject}", row.body, settings.DEFAULT_FROM_EMAIL, [row.recipient.email]
    )
    kind = "Staff notice" if row.event == Notification.Event.MESSAGE else "Alert"
    message.attach_alternative(staff_html(row.subject, row.body, kind=kind), "text/html")
    try:
        message.send()
    except Exception:  # an SMTP outage, a refused address: the error text may quote the server; dropped
        raise ChannelError(_E.SMTP) from None


class MailFailed(Exception):
    """The mail server refused a message or could not be reached. The server's own words are dropped: they may quote
    the address."""


def send_email(address: str, subject: str, text: str, html: str) -> None:
    """One email to one address outside the staff, sent now (PR F9: an issued invoice to a client's contact, design/
    finance.md §4.4), through the configured mail backend: the SMTP server of the environment, decision 18's only mail
    destination. Plain text with an HTML alternative; no attachment. The address serves this call only: nothing here
    logs or stores it, or the subject or the body. Raises ``MailFailed``."""
    message = EmailMultiAlternatives(subject, text, settings.DEFAULT_FROM_EMAIL, [address])
    message.attach_alternative(html, "text/html")
    try:
        accepted = message.send()
    except Exception:  # refused, unreachable, timed out: the error text may quote the server or the address
        raise MailFailed from None
    if accepted != 1:
        raise MailFailed


def deliver(notification_id) -> str | None:
    """Sends one pending, due notification; the state it ends in, or None if there was nothing to do (already sent,
    not due yet, or being sent by another worker right now)."""
    now = timezone.now()
    with transaction.atomic(), audit.batch():
        row = (
            # guard: unscoped-ok: the outbox row this worker claims; SKIP LOCKED keeps a second worker from sending it
            Notification.objects.select_for_update(skip_locked=True, of=("self",))
            .select_related("recipient", "alert")
            .filter(pk=notification_id, state=Notification.State.PENDING, next_attempt_at__lte=now)
            .first()
        )
        if row is None:
            return None
        if row.channel == Notification.Channel.EMAIL and (reason := _blocked(row)):
            row.state, row.last_error = Notification.State.CANCELLED, reason
            row.save(update_fields=["state", "last_error", "updated_at"])
            return row.state
        try:
            _send(row)
        except ChannelError as exc:
            return _failed(row, exc.code, now)
        row.state, row.sent_at, row.last_error = Notification.State.SENT, timezone.now(), _E.NONE
        row.attempts += 1
        row.save(update_fields=["state", "sent_at", "last_error", "attempts", "updated_at"])
        resolve_alert(channel_dedupe(row.channel))  # the channel works again
    return Notification.State.SENT


def channel_dedupe(channel: str) -> str:
    return f"{CHANNEL_FAILING}:{channel}"


_CHANNEL_NAMES = {Notification.Channel.EMAIL: "Email", Notification.Channel.TELEGRAM: "Telegram"}


def _failed(row: Notification, code: str, now) -> str:
    row.attempts += 1
    row.last_error = code
    final = row.attempts >= MAX_ATTEMPTS or code in FINAL_AT_ONCE
    if final:
        row.state = Notification.State.FAILED
    else:
        row.next_attempt_at = now + backoff(row.attempts)
    row.save(update_fields=["attempts", "last_error", "state", "next_attempt_at", "updated_at"])
    if final:
        logger.error(
            "notification %s on %s failed for good after %s attempt(s): %s", row.pk, row.channel, row.attempts, code
        )
        audit.record(
            "notification.failed",
            actor=SYSTEM,
            target_type="notification",
            target_id=row.pk,
            details={"channel": row.channel, "event": row.event, "attempts": row.attempts, "error": code},
        )
    else:
        logger.warning("notification %s on %s failed (attempt %s): %s", row.pk, row.channel, row.attempts, code)
    if final or row.attempts >= CHANNEL_ALERT_AFTER:
        open_alert(
            CHANNEL_FAILING,
            Severity.CRITICAL,
            subject_type=Subject.PANEL,
            dedupe=channel_dedupe(row.channel),
            text=(
                f"{_CHANNEL_NAMES[row.channel]} messages are failing ({code}). Alerts still show in the panel; "
                "check the channel's settings and the network."
            ),
        )
    return row.state


def deliver_due(limit: int = SWEEP_LIMIT) -> int:
    """Beat, every minute: delivers every pending notification that is due (the oldest first). Covers a task lost
    with the broker, a worker that died mid-run and every retry. Returns how many were attempted."""
    # guard: unscoped-ok: the outbox sweep; ids only, each row is claimed again by deliver()
    due = Notification.objects.filter(state=Notification.State.PENDING, next_attempt_at__lte=timezone.now())
    ids = list(due.order_by("next_attempt_at", "id").values_list("pk", flat=True)[:limit])
    for pk in ids:
        deliver(pk)
    return len(ids)


# --- reading: who sees which alerts ---------------------------------------------------------------------------------


def reader_key(user, held=None) -> str:
    held = rbac.effective_permissions(user) if held is None else held
    return next((key for key in (*ALERT_READERS, *AUDIENCE_READERS) if key in held), ALERT_READERS[0])


def _audiences(held) -> list[str]:
    return [audience for audience, keys in AUDIENCE_HOLDERS.items() if any(key in held for key in keys)]


def visible_alerts(user, key: str, held=None, *, messages: bool = False):
    """The alerts ``user`` may see through ``key``: with an alert permission every alert without an audience, and
    those of the audiences the user holds (an Owner: all of them, the Owners' own included); with an audience
    permission only, those alone. A non-Owner never reaches ``OWNERS``: it is not a permission anyone can hold.
    ``held``: the user's effective permissions, when the caller has just read them. ``messages``: also the news that
    work finished well (``tell``), which is no alert: only the inbox asks for it."""
    held = rbac.effective_permissions(user) if held is None else held
    audiences = list(ALL_AUDIENCES) if rbac.is_owner(user) else _audiences(held)
    rows = Alert.objects.for_user(user, key)
    if not messages:
        rows = rows.filter(message=False)
    if key in ALERT_READERS:
        return rows.filter(Q(audience="") | Q(audience__in=audiences))
    return rows.filter(audience__in=audiences)


def today_alerts(user, held, limit: int) -> dict | None:
    """The "Today" page's alerts section (``GET /api/today/``): the open (not acknowledged, not resolved) alerts the
    caller may see, critical first, with the count per severity; ``None`` without an alert or audience permission."""
    if not any(key in held for key in (*ALERT_READERS, *AUDIENCE_READERS)):
        return None
    rows = visible_alerts(user, reader_key(user)).filter(resolved_at__isnull=True, acknowledged_at__isnull=True)
    rank = Case(
        When(severity=Severity.CRITICAL, then=Value(0)),
        When(severity=Severity.WARNING, then=Value(1)),
        default=Value(2),
        output_field=IntegerField(),
    )
    by_severity = rows.aggregate(**{value: Count("id", filter=Q(severity=value)) for value in Severity.values})
    return {
        "count": sum(by_severity.values()),
        "by_severity": by_severity,
        "results": [
            {
                "id": str(alert.pk),
                "severity": alert.severity,
                "subject_type": alert.subject_type,
                "text": alert.text,
                "link": alert.link,
                "opened_at": alert.opened_at,
                "times_seen": alert.times_seen,
                "version": alert.version,
            }
            for alert in rows.annotate(rank=rank).order_by("rank", "-opened_at", "id")[:limit]
        ],
        "can_act": "alerts.ack" in held,
    }
