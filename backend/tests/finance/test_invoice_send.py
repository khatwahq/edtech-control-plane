"""Invoice delivery by email (design/finance.md §4.4, §11.3; PR F9): the body is the invoice, rendered from the issued
snapshot only; the subject names the number and the seller, never an amount; finance.manage, the client's contact
permission and a fresh ``finance.send`` step-up; drafts and void invoices refused; each send recorded (a resend too) and
audited with the contact's id, never the address; the record is written as ``sending`` before the email goes out, then
settled once as ``sent``, or ``failed`` when the mail server refuses; dates in words. The mail
backend is Django's in-memory one (config/settings/test.py): nothing leaves the test. Neutral names, made-up numbers
in ``XXX``, addresses at example.com."""

from __future__ import annotations

import json
import logging
import re
import smtplib
from datetime import timedelta

import pytest
from django.core import mail
from django.core.mail.backends.locmem import EmailBackend
from django.db import DatabaseError, connection, transaction
from django.utils import timezone

from accounts.services import STEP_UP_PURPOSES
from audit.models import AuditEvent
from finance import delivery, finance_settings, invoices
from finance.models import CreditNote, Invoice, InvoiceChangeError, InvoiceSend
from fleet.models import Client, ClientContact

from . import test_invoices as kit
from .conftest import events, sign_in
from .test_invoices import BASE_FEE, PERIOD, contracted, draft_of, issued, path, read, report

# the invoice tests' fixtures, shared by name (as tests/finance/test_overdue_alerts.py does)
boss = kit.boss
today = kit.today
_forget_keys = kit._forget_keys

pytestmark = pytest.mark.django_db

PURPOSE = "finance.send"
COMPANY = "Example Seller Co"
ADDRESS = "billing.contact@example.com"
SENDER = {"finance.manage": "all", "finance.view": "all", "clients.view": "all"}


@pytest.fixture
def sender(db, clock):
    """finance.manage with the client's contacts (clients.view), without the business numbers."""
    return sign_in(clock, "finance.sender@example.test", SENDER)


@pytest.fixture
def company():
    row = finance_settings.current()
    row.company_name = COMPANY
    row.save()
    return row


def plain(platform, actor, clock):
    """A client with a contract without commission terms, its January invoice issued, and two contacts: one with an
    address, one without."""
    invoice = issued(actor, clock, platform)
    # guard: unscoped-ok: test
    with_email = ClientContact.objects.create(
        client=platform.client, name="Contact A", email=ADDRESS, role_label="Accounts"
    )
    # guard: unscoped-ok: test
    ClientContact.objects.create(client=platform.client, name="Contact B", phone="+20 100 000 0000")
    return invoice, with_email


@pytest.fixture
def ready(sender, boss, clock, company):
    platform = contracted(boss, clock, commission=None)
    invoice, contact = plain(platform, boss, clock)
    return platform, invoice, contact


def send(actor, clock, invoice, contact, *, step_up: bool = True, **body):
    if step_up:
        actor.step_up(clock, PURPOSE)
    return actor.send("post", path(invoice.pk, "send"), {"contact": str(contact.pk), **body})


def sends() -> list[InvoiceSend]:
    return list(InvoiceSend.objects.order_by("sent_at", "id"))  # guard: unscoped-ok: test


def test_the_purpose_is_registered():
    assert PURPOSE in STEP_UP_PURPOSES


# --- the email ------------------------------------------------------------------------------------------------------


def test_the_email_is_the_invoice_from_its_snapshot_with_no_amount_in_the_subject(sender, clock, ready):
    platform, invoice, contact = ready
    response = send(sender, clock, invoice, contact)
    assert response.status_code == 201, response.content
    assert response.json()["outcome"] == "sent" and response.json()["message"] is None
    (message,) = mail.outbox
    assert message.subject == f"Invoice {invoice.number} from {COMPANY}"
    assert message.to == [ADDRESS] and message.cc == [] and message.bcc == []
    assert message.attachments == []
    snapshot = json.loads(invoice.snapshot)
    total = "XXX 1,234.56"  # BASE_FEE, formatted with integer steps
    assert BASE_FEE == 123_456 and snapshot["total_minor"] == BASE_FEE
    for amount in (total, "1,234.56", "123456", "1234.56"):
        assert amount not in message.subject
    body = message.body
    assert f"Invoice {invoice.number}" in body and f"From            {COMPANY}" in body
    assert f"To              {platform.client.name}" in body
    due, issued_on = delivery.day(snapshot["due_on"]), delivery.day(snapshot["issued_on"])
    assert f"Due on          {due}" in body and f"Issued on       {issued_on}" in body
    line = delivery.in_words(snapshot["lines"][0]["description"])
    assert f"{line}\n    {total}" in body and f"Total\n    {total}" in body
    (html, kind), *more = message.alternatives
    assert kind == "text/html" and more == []
    assert "<h1" in html and f"Invoice {invoice.number}" in html and total in html
    item, period = line.rsplit(", ", 1)
    assert f">{item}</strong>" in html and f">{period}</div>" in html
    assert "MONTHLY INVOICE" in html and f"Please pay by {due}." in html
    assert "<a" not in html and "Pay" not in html
    lowered = html.lower()
    for forbidden in ("<img", "src=", "href", "http", "url(", "<script", "<link", "@import", "<iframe"):
        assert forbidden not in lowered, forbidden  # no picture, no pixel, no link of any kind


def test_a_change_to_live_data_after_issue_does_not_change_the_email(sender, clock, ready):
    platform, invoice, contact = ready
    assert send(sender, clock, invoice, contact).status_code == 201
    first = mail.outbox[0]
    old_name = platform.client.name
    Client.objects.filter(pk=platform.client.pk).update(name="Renamed Client")  # guard: unscoped-ok: test
    assert send(sender, clock, invoice, contact).status_code == 201
    second = mail.outbox[1]
    assert (second.subject, second.body, second.alternatives) == (first.subject, first.body, first.alternatives)
    assert old_name in second.body and "Renamed Client" not in second.body + second.alternatives[0][0]


def test_the_dates_are_in_words_never_iso(sender, clock, ready):
    assert delivery.day("2026-11-30") == "30 Nov 2026" and delivery.day("2027-01-05") == "5 Jan 2027"
    assert delivery.in_words("Base fee, P, 2026-11-01 to 2026-11-30") == "Base fee, P, 1 Nov 2026 to 30 Nov 2026"
    assert delivery.in_words("Ref 2026-13-45, 12026-01-01") == "Ref 2026-13-45, 12026-01-01"  # not days: as written
    _, invoice, contact = ready
    assert send(sender, clock, invoice, contact).status_code == 201
    (message,) = mail.outbox
    snapshot = json.loads(invoice.snapshot)
    html = message.alternatives[0][0]
    for key in ("issued_on", "due_on", "period_start", "period_end"):
        assert snapshot[key] not in message.subject + message.body + html, key  # no ISO date anywhere
        assert delivery.day(snapshot[key]) in message.body and delivery.day(snapshot[key]) in html
    period = f"{delivery.day(snapshot['period_start'])} to {delivery.day(snapshot['period_end'])}"
    assert f"Period          {period}" in message.body
    assert f"Please pay by {delivery.day(snapshot['due_on'])}, quoting {invoice.number}." in message.body
    assert re.search(r"\d{4}-\d{2}-\d{2}", message.subject + message.body + html) is None


def test_the_money_text_is_integer_arithmetic():
    assert delivery.money(150_000, 2, "EGP") == "EGP 1,500.00"
    assert delivery.money(5, 3, "KWD") == "KWD 0.005"
    assert delivery.money(1_234_567, 0, "JPY") == "JPY 1,234,567"
    assert delivery.money(-1_005, 2, "XXX") == "XXX -10.05"


def test_the_html_escapes_what_the_snapshot_carries(sender, clock, boss, company):
    platform = contracted(boss, clock, commission=None, plan="<b>Plan</b> & co")
    invoice, contact = plain(platform, boss, clock)
    assert send(sender, clock, invoice, contact).status_code == 201
    html = mail.outbox[0].alternatives[0][0]
    assert "<b>Plan</b>" not in html and "&lt;b&gt;Plan&lt;/b&gt; &amp; co" in html


# --- who and what -----------------------------------------------------------------------------------------------------


def test_without_finance_manage_nothing_is_sent_and_the_refusal_is_audited(clock, ready):
    _, invoice, contact = ready
    viewer = sign_in(clock, "finance.viewer2@example.test", {"finance.view": "all", "clients.view": "all"})
    response = viewer.send("post", path(invoice.pk, "send"), {"contact": str(contact.pk)})
    assert response.status_code == 403 and response.json()["code"] == "permission_denied"
    assert viewer.get(path(invoice.pk, "recipients")).status_code == 403
    assert mail.outbox == [] and sends() == []
    (refused,) = events("finance.invoice_sent")
    assert refused.outcome == "refused" and refused.details["refusal"] == "permission_denied"


def test_without_the_contact_permission_the_server_refuses_plainly(clock, ready):
    _, invoice, contact = ready
    blind = sign_in(clock, "finance.blind@example.test", {"finance.manage": "all"})
    response = blind.get(path(invoice.pk, "recipients"))
    assert response.status_code == 403 and response.json()["code"] == "contacts_hidden"
    assert "clients.view" in response.json()["message"]
    response = send(blind, clock, invoice, contact)
    assert response.status_code == 403 and response.json()["code"] == "contacts_hidden"
    assert mail.outbox == [] and sends() == []


def test_a_fresh_step_up_for_this_purpose_is_needed_and_used_once(sender, clock, ready):
    _, invoice, contact = ready
    response = send(sender, clock, invoice, contact, step_up=False)
    assert response.status_code == 403 and response.json()["code"] == "step_up_required"
    sender.step_up(clock, "finance.invoice")  # another purpose's proof does not serve
    response = send(sender, clock, invoice, contact, step_up=False)
    assert response.status_code == 403 and response.json()["code"] == "step_up_required"
    assert send(sender, clock, invoice, contact).status_code == 201
    response = send(sender, clock, invoice, contact, step_up=False)  # spent
    assert response.status_code == 403 and response.json()["code"] == "step_up_required"
    assert len(mail.outbox) == 1 and len(sends()) == 1


def test_a_draft_or_a_void_invoice_is_not_sent(sender, boss, clock, ready):
    _, invoice, contact = ready
    other = contracted(boss, clock, commission=None)
    invoices.generate_drafts(PERIOD)
    draft = draft_of(other)
    # guard: unscoped-ok: test
    draft_contact = ClientContact.objects.create(client=other.client, name="Contact C", email="c@example.com")
    response = send(sender, clock, draft, draft_contact)
    assert response.status_code == 409 and response.json()["code"] == "not_issued"

    boss.step_up(clock, "finance.invoice")
    body = {"version": Invoice.objects.get(pk=invoice.pk).version, "reason": "Made up.", "reason_code": "other"}
    assert boss.send("post", path(invoice.pk, "void"), body).status_code == 200
    response = send(sender, clock, invoice, contact)
    assert response.status_code == 409 and response.json()["code"] == "invoice_void"
    assert mail.outbox == [] and sends() == []


def test_only_a_contact_of_this_client_with_an_address(sender, boss, clock, ready):
    _, invoice, _contact = ready
    no_address = ClientContact.objects.get(name="Contact B")  # guard: unscoped-ok: test
    stranger = contracted(boss, clock, commission=None)
    # guard: unscoped-ok: test
    elsewhere = ClientContact.objects.create(client=stranger.client, name="Contact D", email="d@example.com")
    for wrong in (no_address, elsewhere):
        response = send(sender, clock, invoice, wrong)
        assert response.status_code == 400 and response.json()["code"] == "invalid_contact"
    response = sender.send("post", path(invoice.pk, "send"), {"contact": "not-an-id"})
    assert response.status_code == 400
    assert mail.outbox == [] and sends() == []


def test_the_dialog_lists_the_contacts_with_an_address_masked(sender, clock, ready):
    _, invoice, contact = ready
    response = sender.get(path(invoice.pk, "recipients"))
    assert response.status_code == 200, response.content
    assert response.json() == {
        "results": [{"id": str(contact.pk), "name": "Contact A", "role_label": "Accounts", "email": "b•••@•••"}]
    }
    assert ADDRESS not in response.content.decode()


def test_nothing_is_sent_while_neither_the_document_nor_the_settings_name_the_seller(sender, boss, clock, monkeypatch):
    platform = contracted(boss, clock, commission=None)
    monkeypatch.setattr(invoices, "_seller_part", lambda settings_now: {})  # an older invoice
    invoice, contact = plain(platform, boss, clock)
    row = finance_settings.current()
    row.company_name = ""
    row.save()
    response = send(sender, clock, invoice, contact)
    assert response.status_code == 409 and response.json()["code"] == "company_name_missing"
    assert mail.outbox == [] and sends() == []


def test_an_invoice_with_a_commission_line_needs_the_business_numbers(sender, boss, clock, company):
    platform = contracted(boss, clock)  # the hybrid terms
    report(platform)
    invoice, contact = plain(platform, boss, clock)
    assert invoice.lines.filter(kind="commission").exists()
    response = send(sender, clock, invoice, contact)
    assert response.status_code == 403 and response.json()["code"] == "business_numbers_hidden"
    full = sign_in(clock, "finance.full@example.test", {**SENDER, "clients.business_metrics": "all"})
    assert send(full, clock, invoice, contact).status_code == 201
    assert "Commission" in mail.outbox[0].body


# --- the record, the audit and the logs -------------------------------------------------------------------------------


def test_each_send_is_recorded_and_audited_without_the_address_or_an_amount(sender, clock, ready, caplog):
    _, invoice, contact = ready
    caplog.set_level(logging.DEBUG)
    assert send(sender, clock, invoice, contact).status_code == 201
    assert send(sender, clock, invoice, contact).status_code == 201  # a resend is allowed, and recorded too
    first, second = sends()
    for row in (first, second):
        assert (row.invoice_id, row.credit_note_id, row.contact_id) == (invoice.pk, None, contact.pk)
        assert row.sent_by_id == sender.user.pk and row.outcome == "sent"
    audited = events("finance.invoice_sent")
    started = events("finance.invoice_send_started")
    assert [event.details["send_id"] for event in audited] == [str(first.pk), str(second.pk)]
    assert [event.details["send_id"] for event in started] == [str(first.pk), str(second.pk)]
    common = {
        "send_id": str(first.pk),
        "invoice_id": str(invoice.pk),
        "client_id": str(invoice.client_id),
        "number": invoice.number,
        "credit_note_number": None,
        "contact_id": str(contact.pk),
    }
    assert started[0].details == common and started[0].seq < audited[0].seq
    assert audited[0].details == {**common, "result": "sent"}
    everything = json.dumps([e.details for e in AuditEvent.objects.all()])  # guard: unscoped-ok: test
    assert ADDRESS not in everything and "123456" not in everything and "1,234.56" not in everything
    logged = caplog.text
    assert ADDRESS not in logged and "1,234.56" not in logged and "123456" not in logged
    detail = read(sender, invoice)
    assert [item["id"] for item in detail["sends"]] == [str(second.pk), str(first.pk)]  # newest first
    assert detail["sends"][0]["contact"] == str(contact.pk) and detail["sends"][0]["outcome"] == "sent"
    assert ADDRESS not in json.dumps(detail)


@pytest.mark.parametrize("error", [smtplib.SMTPRecipientsRefused({}), ConnectionRefusedError(), TimeoutError()])
def test_a_mail_server_that_refuses_or_is_unreachable_gives_a_failed_record(
    sender, clock, ready, caplog, error, monkeypatch
):
    _, invoice, contact = ready

    def refuse(self, *args, **kwargs):
        raise error

    monkeypatch.setattr("django.core.mail.backends.locmem.EmailBackend.send_messages", refuse)
    caplog.set_level(logging.DEBUG)
    response = send(sender, clock, invoice, contact)
    assert response.status_code == 201, response.content
    data = response.json()
    assert data["outcome"] == "failed" and data["message"] == delivery.FAILED_TEXT
    (row,) = sends()
    assert row.outcome == "failed"
    (event,) = events("finance.invoice_sent")
    assert event.outcome == "success" and event.details["result"] == "failed"
    assert len(events("finance.invoice_send_started")) == 1
    assert invoice.number in caplog.text and ADDRESS not in caplog.text and "1,234.56" not in caplog.text
    assert read(sender, invoice)["sends"][0]["message"] == delivery.FAILED_TEXT


def test_a_credit_note_is_sent_the_same_way(sender, boss, clock, ready):
    _, invoice, contact = ready
    boss.step_up(clock, "finance.invoice")
    body = {"version": Invoice.objects.get(pk=invoice.pk).version, "amount_minor": 23_456, "reason": "Made up."}
    assert boss.send("post", path(invoice.pk, "credit-notes"), body).status_code == 201
    note = CreditNote.objects.get(invoice=invoice)  # guard: unscoped-ok: test
    response = send(sender, clock, invoice, contact, credit_note=str(note.pk))
    assert response.status_code == 201, response.content
    (message,) = mail.outbox
    assert message.subject == f"Credit note {note.number} from {COMPANY}"
    assert "234.56" not in message.subject
    assert f"Against invoice     {invoice.number}" in message.body and "Amount credited\n    XXX 234.56" in message.body
    ((html, mime),) = message.alternatives
    assert mime == "text/html" and "CREDIT NOTE" in html and "Amount credited" in html and "<a" not in html
    (row,) = sends()
    assert row.credit_note_id == note.pk
    (event,) = events("finance.invoice_sent")
    assert event.details["credit_note_number"] == note.number and event.details["number"] == invoice.number
    other = contracted(boss, clock, commission=None)
    foreign, _ = plain(other, boss, clock)
    response = send(sender, clock, foreign, contact, credit_note=str(note.pk))  # not this invoice's credit note
    assert response.status_code in (400, 404)


def test_the_record_is_sending_while_the_email_goes_out(sender, clock, ready, monkeypatch):
    """The row and its first audit event are committed before the mail backend is called."""
    _, invoice, contact = ready
    seen = []
    deliver = EmailBackend.send_messages

    def watch(self, messages):
        seen.append(([row.outcome for row in sends()], [e.details["result"] for e in events("finance.invoice_sent")]))
        seen.append(len(events("finance.invoice_send_started")))
        return deliver(self, messages)

    monkeypatch.setattr("django.core.mail.backends.locmem.EmailBackend.send_messages", watch)
    response = send(sender, clock, invoice, contact)
    assert response.status_code == 201 and response.json()["outcome"] == "sent"
    assert seen == [(["sending"], []), 1]
    (row,) = sends()
    assert row.outcome == "sent" and len(mail.outbox) == 1


def test_a_send_cut_short_after_the_email_leaves_a_sending_row_never_no_record(sender, clock, ready, monkeypatch):
    """The process dies between the email and its outcome (here: the update fails): the email went, and its record
    stays ``sending``, shown as "Sending" and, after a few minutes, as not confirmed."""
    _, invoice, contact = ready

    def die(self, outcome):
        raise RuntimeError("the process stopped")

    monkeypatch.setattr(InvoiceSend, "settle", die)
    sender.client.raise_request_exception = False
    response = send(sender, clock, invoice, contact)
    assert response.status_code == 500
    assert len(mail.outbox) == 1
    (row,) = sends()
    assert row.outcome == "sending"
    (started,) = events("finance.invoice_send_started")
    assert started.details["send_id"] == str(row.pk) and events("finance.invoice_sent") == []
    monkeypatch.undo()
    shown = read(sender, invoice)["sends"][0]
    assert shown["outcome"] == "sending" and shown["message"] is None  # just now: still "Sending"
    # guard: unscoped-ok: test
    InvoiceSend.objects.create(
        invoice=invoice,
        contact_id=contact.pk,
        sent_by=sender.user,
        sent_at=timezone.now() - delivery.SENDING_FOR - timedelta(seconds=1),
        outcome="sending",
    )
    old = read(sender, invoice)["sends"][1]
    assert old["outcome"] == "sending" and old["message"] == delivery.UNKNOWN_TEXT


def test_a_mail_error_is_recorded_as_failed_not_left_sending(sender, clock, ready, monkeypatch):
    _, invoice, contact = ready

    def refuse(address, subject, text, html):
        assert [row.outcome for row in sends()] == ["sending"]
        raise delivery.mail.MailFailed

    monkeypatch.setattr(delivery.mail, "send_email", refuse)
    response = send(sender, clock, invoice, contact)
    assert response.status_code == 201 and response.json()["outcome"] == "failed"
    assert [row.outcome for row in sends()] == ["failed"]
    response = send(sender, clock, invoice, contact, step_up=False)  # the failed attempt spent the proof
    assert response.status_code == 403 and response.json()["code"] == "step_up_required"


def test_a_refused_send_leaves_no_row(sender, clock, ready):
    _, invoice, contact = ready
    assert send(sender, clock, invoice, contact, step_up=False).status_code == 403
    assert sends() == [] and events("finance.invoice_send_started") == [] and mail.outbox == []


def test_a_send_record_changes_once_from_sending_to_its_outcome(sender, clock, ready):
    _, invoice, contact = ready
    assert send(sender, clock, invoice, contact).status_code == 201
    (row,) = sends()
    row.outcome = "failed"
    with pytest.raises(InvoiceChangeError):
        row.save()
    with transaction.atomic(), pytest.raises(InvoiceChangeError):
        row.settle("failed")  # already settled
    with pytest.raises(InvoiceChangeError):
        row.delete()
    with pytest.raises(InvoiceChangeError):
        InvoiceSend.objects.all().update(outcome="failed")  # guard: unscoped-ok: test
    with pytest.raises(InvoiceChangeError):
        # guard: unscoped-ok: test
        InvoiceSend.objects.create(invoice=invoice, contact_id=contact.pk, sent_by=sender.user, sent_at=timezone.now(),
                                   outcome="sent")  # fmt: skip
    for statement in (
        "UPDATE finance_invoicesend SET outcome = 'failed'",
        "UPDATE finance_invoicesend SET outcome = 'sending'",
        "DELETE FROM finance_invoicesend",
        "TRUNCATE finance_invoicesend CASCADE",
        "INSERT INTO finance_invoicesend (id, created_at, updated_at, contact_id, sent_at, outcome, invoice_id,"
        " sent_by_id) SELECT gen_random_uuid(), now(), now(), contact_id, now(), 'sent', invoice_id, sent_by_id"
        " FROM finance_invoicesend",
    ):
        with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(statement)
    assert InvoiceSend.objects.get().outcome == "sent"  # guard: unscoped-ok: test


def test_a_sending_record_moves_once_and_only_its_outcome(sender, clock, ready):
    _, invoice, contact = ready
    # guard: unscoped-ok: test
    row = InvoiceSend.objects.create(
        invoice=invoice, contact_id=contact.pk, sent_by=sender.user, sent_at=timezone.now(), outcome="sending"
    )
    with transaction.atomic(), pytest.raises(InvoiceChangeError):
        row.settle("sending")
    for statement in (
        "UPDATE finance_invoicesend SET contact_id = gen_random_uuid(), outcome = 'sent'",
        "UPDATE finance_invoicesend SET sent_at = now() - interval '1 day', outcome = 'sent'",
        "UPDATE finance_invoicesend SET outcome = 'unknown'",
    ):
        with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
            cursor.execute(statement)
    with transaction.atomic():
        row.settle("sent")
    assert InvoiceSend.objects.get().outcome == "sent"  # guard: unscoped-ok: test
    with pytest.raises(DatabaseError), transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("UPDATE finance_invoicesend SET outcome = 'failed'")


# --- the company name in Settings -------------------------------------------------------------------------------------


def test_the_company_name_is_a_setting_changed_with_a_step_up_and_audited_by_name(clock):
    owner_like = sign_in(clock, "finance.settings@example.test", {"finance.manage": "all"})
    url = "/api/finance/settings/"
    assert owner_like.get(url).json()["company_name"] is None
    owner_like.step_up(clock, "finance.settings")
    version = finance_settings.current().version
    response = owner_like.send("patch", url, {"version": version, "company_name": "  Example Seller Co  "})
    assert response.status_code == 200, response.content
    assert response.json()["company_name"] == COMPANY
    assert events("finance.settings_changed")[-1].details == {"fields": ["company_name"]}
    owner_like.step_up(clock, "finance.settings")
    version = finance_settings.current().version
    response = owner_like.send("patch", url, {"version": version, "company_name": "Two\nlines"})
    assert response.status_code == 400 and response.json()["code"] == "invalid_name"
