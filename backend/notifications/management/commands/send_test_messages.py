"""Host-side: sends ONE test message on each channel, Telegram and email, and says whether each got through
(deploy/RUNBOOK.md step 14). Run it after the first Owner exists, and again whenever the SMTP or Telegram settings
change:

    python manage.py send_test_messages --email <an active staff user's address> [--label <label>]

Telegram goes to the configured chat; the email goes to that staff user (only staff users receive mail from the panel).
Idempotent: the label (default: today's UTC date) names the test, and a label already used sends nothing again; pass a
new label to send another. Each message is an ordinary outbox row, delivered here at once; one that fails is retried by
the worker like any message, and repeated failures open the usual "channel failing" alert. Audited
(``notification.test_queued``, actor ``host``). Prints the channel and its state or fixed error code only: never the
bot token, the chat, an SMTP setting or the address.

Exit status 0 when both messages were sent (now or by an earlier run with the same label), 1 otherwise."""

from __future__ import annotations

import time
from datetime import UTC

from django.core.management.base import BaseCommand, CommandError
from django.utils import timezone

from accounts.models import StaffUser
from notifications import services, telegram
from notifications.models import Notification

WAIT_SECONDS = 20  # for a row the worker claimed first (both use SKIP LOCKED: only one of them sends it)


class Command(BaseCommand):
    help = "Send one test message on Telegram and by email, and report whether each got through."

    def add_arguments(self, parser):
        parser.add_argument("--email", required=True, help="the address of an active staff user (the email recipient)")
        parser.add_argument("--label", default="", help="names this test (default: today's UTC date)")

    def handle(self, *args, email, label, **options):
        label = label or timezone.now().strftime("%Y-%m-%d")
        if not services.TEST_LABEL.fullmatch(label):
            raise CommandError("--label must be 1-32 lower-case letters, digits or dashes.")
        if not telegram.configured():
            raise CommandError(
                "Telegram is not configured (TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID in deploy/.env); "
                "nothing was queued."
            )
        # guard: unscoped-ok: host command; the one staff user named on the command line
        user = StaffUser.objects.filter(email__iexact=email.strip(), is_active=True, activated_at__isnull=False).first()
        if user is None:
            raise CommandError("No active, activated staff user has that address; nothing was queued.")

        failed = 0
        for row, queued in services.queue_test_messages(user, label):
            state = self._deliver(row) if queued or row.state == Notification.State.PENDING else row
            failed += self._report(state, queued, label)
        if failed:
            raise CommandError(f"{failed} test message(s) not sent; see the lines above.", returncode=1)

    def _deliver(self, row: Notification) -> Notification:
        services.deliver(row.pk)
        deadline = time.monotonic() + WAIT_SECONDS
        while True:
            # guard: unscoped-ok: host command; the outbox row it just queued
            row = Notification.objects.get(pk=row.pk)
            if row.state != Notification.State.PENDING or row.attempts or time.monotonic() > deadline:
                return row
            time.sleep(1)

    def _report(self, row: Notification, queued: bool, label: str) -> int:
        channel = row.channel
        if row.state == Notification.State.SENT:
            when = row.sent_at.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")
            if queued:
                self.stdout.write(f"{channel}: sent ({when})")
            else:
                self.stdout.write(f"{channel}: already sent for label {label} ({when}); nothing sent again")
            return 0
        error = row.last_error or "not attempted yet"
        if row.state == Notification.State.PENDING:
            self.stdout.write(
                f"{channel}: NOT sent ({error}); the worker retries it. Check the settings, then the logs"
            )
        else:
            self.stdout.write(f"{channel}: NOT sent ({row.state}, {error})")
        return 1
