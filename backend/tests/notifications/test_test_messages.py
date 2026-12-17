"""The ``send_test_messages`` host command (deploy/RUNBOOK.md step 14): one test message on Telegram and one email,
delivered at once through the outbox, idempotent per label, audited, and never printing the token, the chat or the
address. Telegram is faked at the HTTP boundary (conftest) and email is Django's locmem backend: no network."""

from __future__ import annotations

import io
import logging
import smtplib

import pytest
from django.core import mail
from django.core.management import call_command
from django.core.management.base import CommandError

from audit.models import AuditEvent
from notifications import services, telegram
from notifications.models import Notification
from tests.accounts.conftest import make_user

from .conftest import FAKE_CHAT, FAKE_TOKEN

pytestmark = pytest.mark.django_db
ADDRESS = "owner@example.test"


@pytest.fixture
def staff(db):
    user, _ = make_user(ADDRESS, owner=True)
    return user


def run(*args: str) -> str:
    out = io.StringIO()
    call_command("send_test_messages", *args, stdout=out)
    return out.getvalue()


def test_one_message_on_each_channel_is_sent_and_reported(staff, fake_telegram, caplog):
    caplog.set_level(logging.DEBUG)
    out = run("--email", ADDRESS, "--label", "first")
    assert out.startswith("telegram: sent (") and "\nemail: sent (" in out
    assert len(fake_telegram.texts) == 1 and fake_telegram.texts[0].startswith("Test message from the control plane")
    (message,) = mail.outbox
    assert message.to == [ADDRESS] and message.subject == "[Control Plane] Test message"
    rows = Notification.objects.order_by("channel")
    assert [(r.channel, r.state, r.event, r.severity) for r in rows] == [
        ("email", "sent", "message", "info"),
        ("telegram", "sent", "message", "info"),
    ]
    # never the token, the chat or the address in the output or the logs
    for secret in (FAKE_TOKEN, FAKE_TOKEN.split(":")[1], FAKE_CHAT, ADDRESS):
        assert secret not in out and secret not in caplog.text


def test_it_is_idempotent_per_label(staff, fake_telegram):
    run("--email", ADDRESS, "--label", "first")
    out = run("--email", ADDRESS, "--label", "first")
    assert "telegram: already sent for label first" in out and "email: already sent for label first" in out
    assert len(fake_telegram.texts) == 1 and len(mail.outbox) == 1
    assert Notification.objects.count() == 2
    run("--email", ADDRESS, "--label", "second")  # a new label is a new test
    assert len(fake_telegram.texts) == 2 and len(mail.outbox) == 2


def test_the_default_label_is_todays_date(staff, fake_telegram):
    run("--email", ADDRESS)
    run("--email", ADDRESS)
    assert len(fake_telegram.texts) == 1
    assert Notification.objects.filter(dedupe__regex=r"^notifications\.test:\d{4}-\d{2}-\d{2}:telegram$").count() == 1


def test_it_is_audited_once_per_label_with_the_channels_only(staff, fake_telegram):
    run("--email", ADDRESS, "--label", "first")
    run("--email", ADDRESS, "--label", "first")
    (event,) = AuditEvent.objects.filter(action="notification.test_queued")
    assert (event.actor_label, event.details) == ("host", {"channels": ["telegram", "email"]})


def test_a_failing_channel_is_reported_and_left_to_the_worker(staff, fake_telegram, monkeypatch):
    fake_telegram.down()

    def smtp_down(*args, **kwargs):
        raise smtplib.SMTPAuthenticationError(535, b"user smtp-user password hunter2 rejected")

    monkeypatch.setattr("django.core.mail.EmailMultiAlternatives.send", smtp_down)
    with pytest.raises(CommandError) as raised:
        out = io.StringIO()
        call_command("send_test_messages", "--email", ADDRESS, "--label", "down", stdout=out)
    assert raised.value.returncode == 1 and "2 test message(s) not sent" in str(raised.value)
    text = out.getvalue()
    assert "telegram: NOT sent (network); the worker retries it" in text
    assert "email: NOT sent (smtp); the worker retries it" in text
    assert "hunter2" not in text
    assert set(Notification.objects.values_list("state", "attempts")) == {("pending", 1)}

    # the channels come back: a run with the same label sends nothing new, the worker's retry does
    fake_telegram.up()
    monkeypatch.undo()
    monkeypatch.setattr(telegram.http.client, "HTTPSConnection", fake_telegram.connection_class())
    monkeypatch.setenv(telegram.TOKEN_ENV, FAKE_TOKEN)
    monkeypatch.setenv(telegram.CHAT_ENV, FAKE_CHAT)
    Notification.objects.update(next_attempt_at=Notification.objects.first().created_at)
    assert services.deliver_due() == 2
    assert run("--email", ADDRESS, "--label", "down").count("already sent for label down") == 2


@pytest.mark.parametrize(
    "address",
    ["nobody@example.test", "inactive@example.test", "pending@example.test"],
    ids=["unknown", "inactive", "not-activated"],
)
def test_the_recipient_must_be_an_active_activated_staff_user(staff, fake_telegram, address):
    make_user("inactive@example.test", is_active=False)
    make_user("pending@example.test", activated_at=None)
    with pytest.raises(CommandError, match="No active, activated staff user"):
        run("--email", address)
    assert Notification.objects.count() == 0 and not fake_telegram.requests


def test_the_address_is_matched_without_case(staff, fake_telegram):
    assert "email: sent" in run("--email", "  Owner@Example.TEST ", "--label", "case")
    assert mail.outbox[0].to == [ADDRESS]


def test_nothing_is_queued_when_telegram_is_not_configured(staff, fake_telegram, monkeypatch):
    monkeypatch.delenv(telegram.TOKEN_ENV)
    with pytest.raises(CommandError, match="Telegram is not configured"):
        run("--email", ADDRESS)
    assert Notification.objects.count() == 0 and not mail.outbox


@pytest.mark.parametrize("label", ["Upper", "-dash-first", "with space", "x" * 33, "a;b"])
def test_a_bad_label_is_refused(staff, fake_telegram, label):
    with pytest.raises(CommandError, match="--label"):
        run("--email", ADDRESS, "--label", label)
    assert Notification.objects.count() == 0


def test_the_service_refuses_an_inactive_recipient_and_a_bad_label(staff):
    with pytest.raises(ValueError):
        services.queue_test_messages(staff, "Bad Label")
    staff.is_active = False
    with pytest.raises(ValueError):
        services.queue_test_messages(staff, "ok")
