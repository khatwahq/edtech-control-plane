"""Alerts and the messages that carry them (DATA_MODEL.md, "Alerts as built"; design/phase-3.md §6.1).

An ``Alert`` is a condition someone must see: it is open until the code that raised it resolves it. At most one alert
is open per ``dedupe`` value (a partial unique index), so a condition seen again only moves ``last_seen_at``.

A ``Notification`` is one message on one channel, kept as an outbox row: written in the same transaction as the alert
(or the event) it reports, then delivered by the worker. A failed send is retried with backoff until it succeeds or
runs out of attempts (``failed``); a failure is never silent (``services.deliver``). In-app is not a notification row:
the alert rows themselves are the in-app channel.

Texts are written by the code that raises the alert. They name the condition and its server or client; they never
carry a secret, a token, a key, a signature or a student's personal data (the callers' contract, design §6.1).
Email notifications store the recipient's id, never the address. Rows are never deleted by the application.

An alert row can also be a **message** (``message``; ``services.tell``): news that a piece of work finished well. It is
no condition, so it is written already resolved, at ``info``: whatever reads open alerts (health, Today, the counts of
problems) never sees it. Only the inbox shows it, and nothing is sent about it.

An ``InboxState`` is what one person did with one alert in their inbox (``notifications.inbox``): read it, put it away.
It is theirs alone and never changes the alert.
"""

from __future__ import annotations

from django.conf import settings
from django.db import models
from django.db.models import Q
from django.utils import timezone

from core.models import BaseModel
from core.querysets import ScopedManager, ScopedQuerySet

ALERT_READERS = ("alerts.view", "alerts.ack")
# An alert may be meant for the holders of one permission only, and Owners: its ``audience`` (design/finance.md §7.4,
# so an operator never sees a client's payment state). Such an alert is shown in-app and emailed only to them, never to
# the other alert readers, and never sent to Telegram (one shared chat that no permission can narrow; FQ11).
AUDIENCES = ("finance.view", "finance.manage", "finance.expenses.view")
# Who holds an audience: the permission itself, or one that reads the same things.
AUDIENCE_HOLDERS = {
    "finance.view": ("finance.view",),
    "finance.manage": ("finance.manage",),  # something only its holders can decide
    "finance.expenses.view": ("finance.expenses.view", "finance.expenses.manage"),
}
AUDIENCE_READERS = tuple(key for keys in AUDIENCE_HOLDERS.values() for key in keys)
# An alert for Owners alone (the suspension proposal, design/finance.md §5): no permission reaches it, whatever a person
# holds (alerts.view, finance.view, every other one); only the Owner role does. Not a permission key (no dot), so it can
# never be granted, and it is never sent to Telegram either.
OWNERS = "owners"
ALL_AUDIENCES = (*AUDIENCES, OWNERS)
KIND_PATTERN = r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$"
# an alert's link: a path of this panel, never "//", another host, a query or a fragment
LINK_PATTERN = r"^/[a-z0-9_-][a-z0-9/_-]{0,198}$"
MAX_TEXT = 500  # characters of an alert's text
MAX_BODY = 3500  # characters of a message body (Telegram allows 4096)


class Severity(models.TextChoices):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


RANK = {Severity.INFO: 1, Severity.WARNING: 2, Severity.CRITICAL: 3}


class Subject(models.TextChoices):
    PANEL = "panel"
    SERVER = "server"
    CLIENT = "client"


class AlertQuerySet(ScopedQuerySet):
    scope_permissions = frozenset(ALERT_READERS + AUDIENCE_READERS)


class Alert(BaseModel):
    kind = models.CharField(max_length=64)  # "<area>.<condition>", e.g. "health.down"; the caller's
    severity = models.CharField(max_length=10, choices=Severity.choices)
    subject_type = models.CharField(max_length=10, choices=Subject.choices)
    subject_id = models.UUIDField(null=True, blank=True)  # the server's or client's id; empty for the panel
    dedupe = models.CharField(max_length=200)
    text = models.CharField(max_length=MAX_TEXT)
    audience = models.CharField(max_length=64, blank=True, default="")  # "": every alert reader; else ALL_AUDIENCES
    # a panel path where the condition is handled (e.g. "/finance/conflicts/<id>"), or "": the caller's, never a URL
    link = models.CharField(max_length=200, blank=True, default="")
    opened_at = models.DateTimeField(default=timezone.now)
    last_seen_at = models.DateTimeField(default=timezone.now)
    times_seen = models.PositiveIntegerField(default=1)
    resolved_at = models.DateTimeField(null=True, blank=True, db_index=True)
    acknowledged_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    acknowledged_at = models.DateTimeField(null=True, blank=True)
    version = models.PositiveIntegerField(default=1)
    # What a person marked in their inbox holds for one revision: an escalation starts the next one, so the alert is
    # unread again for everyone. Not ``version``, which an acknowledgement moves too.
    revision = models.PositiveSmallIntegerField(default=1)
    escalated_at = models.DateTimeField(null=True, blank=True)  # the last escalation
    # news for the inbox, not a condition (services.tell): never open, never sent, once per ``dedupe`` for good
    message = models.BooleanField(default=False, db_default=False)

    objects = ScopedManager.from_queryset(AlertQuerySet)()

    class Meta:
        ordering = ("-opened_at", "-id")
        constraints = [
            models.UniqueConstraint(
                fields=["dedupe"], condition=Q(resolved_at__isnull=True), name="notifications_alert_one_open_per_dedupe"
            ),
            models.CheckConstraint(
                condition=Q(severity__in=["info", "warning", "critical"]), name="notifications_alert_severity_fixed"
            ),
            models.CheckConstraint(
                condition=Q(subject_type="panel", subject_id__isnull=True)
                | Q(subject_type__in=["server", "client"], subject_id__isnull=False),
                name="notifications_alert_subject_matches_type",
            ),
            models.CheckConstraint(
                condition=Q(acknowledged_by__isnull=True, acknowledged_at__isnull=True)
                | Q(acknowledged_by__isnull=False, acknowledged_at__isnull=False),
                name="notifications_alert_ack_both_or_neither",
            ),
            models.CheckConstraint(condition=Q(kind__regex=KIND_PATTERN), name="notifications_alert_kind_shape"),
            models.CheckConstraint(
                condition=Q(audience__in=["", *ALL_AUDIENCES]), name="notifications_alert_audience_known"
            ),
            models.CheckConstraint(
                condition=Q(link="") | Q(link__regex=LINK_PATTERN), name="notifications_alert_link_is_a_panel_path"
            ),
            models.CheckConstraint(
                condition=Q(message=False)
                | Q(severity="info", resolved_at__isnull=False, acknowledged_at__isnull=True),
                name="notifications_alert_message_is_no_problem",
            ),
            models.UniqueConstraint(
                fields=["dedupe"], condition=Q(message=True), name="notifications_alert_one_message_per_dedupe"
            ),
        ]

    def __str__(self) -> str:
        return f"Alert {self.pk}"


class NotificationQuerySet(ScopedQuerySet):
    scope_permissions = frozenset(ALERT_READERS + AUDIENCE_READERS)  # the delivery state shown with an alert


class Notification(BaseModel):
    class Channel(models.TextChoices):
        EMAIL = "email"
        TELEGRAM = "telegram"

    class Event(models.TextChoices):
        OPENED = "opened"
        ESCALATED = "escalated"
        RESOLVED = "resolved"
        MESSAGE = "message"  # not about an alert: the audit anchor, a host-command notice

    class State(models.TextChoices):
        PENDING = "pending"
        SENT = "sent"
        FAILED = "failed"  # every attempt failed (an alert reports it, services.deliver)
        CANCELLED = "cancelled"  # the recipient may no longer read alerts: nothing was sent to them

    class Error(models.TextChoices):
        NONE = ""
        NETWORK = "network"
        RATE_LIMITED = "rate_limited"
        UNAUTHORIZED = "unauthorized"
        BAD_REQUEST = "bad_request"
        BAD_RESPONSE = "bad_response"
        NOT_CONFIGURED = "not_configured"
        SMTP = "smtp"
        RECIPIENT_INACTIVE = "recipient_inactive"
        NO_PERMISSION = "no_permission"

    alert = models.ForeignKey(Alert, null=True, blank=True, on_delete=models.PROTECT, related_name="notifications")
    event = models.CharField(max_length=10, choices=Event.choices)
    severity = models.CharField(max_length=10, choices=Severity.choices)  # the alert's when this was queued
    channel = models.CharField(max_length=10, choices=Channel.choices)
    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.PROTECT, related_name="+"
    )
    # A message that is not about an alert names itself here, so it is queued once (the anchor: one per day).
    dedupe = models.CharField(max_length=200, blank=True, default="")
    subject = models.CharField(max_length=200)
    body = models.TextField(max_length=MAX_BODY)
    state = models.CharField(max_length=10, choices=State.choices, default=State.PENDING)
    attempts = models.PositiveSmallIntegerField(default=0)
    next_attempt_at = models.DateTimeField(default=timezone.now)
    sent_at = models.DateTimeField(null=True, blank=True)
    last_error = models.CharField(max_length=20, choices=Error.choices, blank=True, default=Error.NONE)

    objects = ScopedManager.from_queryset(NotificationQuerySet)()

    class Meta:
        ordering = ("created_at", "id")
        indexes = [
            models.Index(fields=["next_attempt_at"], condition=Q(state="pending"), name="notifications_due"),
        ]
        constraints = [
            # email goes to one staff user; Telegram goes to the one configured chat
            models.CheckConstraint(
                condition=Q(channel="email", recipient__isnull=False) | Q(channel="telegram", recipient__isnull=True),
                name="notifications_notification_recipient_matches_channel",
            ),
            models.CheckConstraint(
                condition=Q(event="message", alert__isnull=True)
                | Q(event__in=["opened", "escalated", "resolved"], alert__isnull=False),
                name="notifications_notification_event_matches_alert",
            ),
            models.CheckConstraint(
                condition=Q(severity__in=["info", "warning", "critical"]),
                name="notifications_notification_severity_fixed",
            ),
            models.CheckConstraint(
                condition=Q(state__in=["pending", "sent", "failed", "cancelled"]),
                name="notifications_notification_state_fixed",
            ),
            # no duplicate message: one per alert, event, severity, channel and recipient (an alert escalated twice,
            # info to warning to critical, has two "escalated" messages, one per severity)
            models.UniqueConstraint(
                fields=["alert", "event", "severity", "channel", "recipient"],
                condition=Q(alert__isnull=False, recipient__isnull=False),
                name="notifications_one_email_per_alert_event",
            ),
            models.UniqueConstraint(
                fields=["alert", "event", "severity", "channel"],
                condition=Q(alert__isnull=False, recipient__isnull=True),
                name="notifications_one_telegram_per_alert_event",
            ),
            models.UniqueConstraint(
                fields=["dedupe"], condition=~Q(dedupe=""), name="notifications_one_message_per_dedupe"
            ),
        ]

    def __str__(self) -> str:
        return f"Notification {self.pk}"


class InboxStateQuerySet(ScopedQuerySet):
    owner_field = "user"  # SELF only: nobody reads what another person has read


class InboxState(BaseModel):
    """One person read (and maybe put away) one alert, as it was at ``revision``. No row, or a row of an earlier
    revision: unread. The alert's text and details are never copied here: what the person sees is read from the alert,
    with the permissions they hold then. Written only by ``notifications.inbox``; never deleted by the application."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    # CASCADE: an alert is deleted by the development seed alone, and the state means nothing without it
    alert = models.ForeignKey(Alert, on_delete=models.CASCADE, related_name="inbox_states")
    revision = models.PositiveSmallIntegerField()
    read_at = models.DateTimeField()
    done_at = models.DateTimeField(null=True, blank=True)

    objects = ScopedManager.from_queryset(InboxStateQuerySet)()

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["user", "alert"], name="notifications_one_inbox_state_per_person"),
        ]

    def __str__(self) -> str:
        return f"InboxState {self.pk}"
