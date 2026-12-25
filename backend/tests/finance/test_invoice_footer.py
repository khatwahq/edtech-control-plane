"""The invoice footer (screen 29, IV2): one line of plain text in the finance Settings, changed like the company name,
copied into an invoice's snapshot at issue. An issued invoice never changes: not its snapshot, not its email, not what
the API says; one issued without a footer (or before there was one) reads as "no footer"."""

from __future__ import annotations

import json

import pytest
from django.core import mail
from django.core.management import call_command
from django.db import connection

from audit.models import AuditEvent
from finance import delivery, finance_settings, invoices
from finance.models import INVOICE_FOOTER_MAX, Invoice

from . import test_invoice_send as send_kit
from . import test_invoices as kit
from .conftest import events, sign_in
from .test_invoices import contracted, credit, draft_of, issued, read

boss = kit.boss
today = kit.today
_forget_keys = kit._forget_keys
sender = send_kit.sender
company = send_kit.company

pytestmark = pytest.mark.django_db

URL = "/api/finance/settings/"
FOOTER = "Thank you for learning with us."
HOSTILE = '<script>alert(1)</script><img src=x onerror="y"> & co'


def change(actor, clock, text, *, step_up: bool = True, **body):
    if step_up:
        actor.step_up(clock, "finance.settings")
    return actor.send("patch", URL, {"version": finance_settings.current().version, "invoice_footer": text, **body})


def put(text: str) -> None:
    row = finance_settings.current()
    row.invoice_footer = text
    row.save()


def emailed(invoice: Invoice) -> delivery.Email:
    return delivery.render_invoice(invoice.snapshot, "Example Seller Co")


# --- the setting ----------------------------------------------------------------------------------------------------


def test_it_starts_empty_and_is_changed_with_a_step_up_and_audited_by_name_only(boss, clock):
    assert boss.get(URL).json()["invoice_footer"] is None
    refused = change(boss, clock, FOOTER, step_up=False)
    assert refused.status_code == 403 and refused.json()["code"] == "step_up_required"
    before = finance_settings.current().version
    response = change(boss, clock, f"  {FOOTER} ")
    assert response.status_code == 200, response.content
    assert response.json()["invoice_footer"] == FOOTER and response.json()["version"] == before + 1
    assert events("finance.settings_changed")[-1].details == {"fields": ["invoice_footer"]}
    # guard: unscoped-ok: test
    assert not any(FOOTER in json.dumps(event.details) for event in AuditEvent.objects.all())
    assert change(boss, clock, "").json()["invoice_footer"] is None  # cleared


def test_it_needs_finance_manage_and_the_version(boss, clock):
    viewer = sign_in(clock, "finance.reader@example.test", {"finance.view": "all"})
    response = viewer.send("patch", URL, {"version": 1, "invoice_footer": FOOTER})
    assert response.status_code == 403 and response.json()["code"] == "permission_denied"
    missing = boss.send("patch", URL, {"invoice_footer": FOOTER})
    assert missing.status_code == 428
    stale = boss.send("patch", URL, {"version": 9, "invoice_footer": FOOTER})
    assert stale.status_code == 409 and stale.json()["code"] == "stale_version"
    assert finance_settings.current().invoice_footer == ""


def test_it_is_one_line_with_a_limit(boss, clock):
    for text in ("Two\nlines", "Tab\there", "Bell\x07"):
        response = change(boss, clock, text)
        assert response.status_code == 400 and response.json()["code"] == "invalid_footer", text
    assert change(boss, clock, "x" * (INVOICE_FOOTER_MAX + 1)).status_code == 400
    assert change(boss, clock, None).status_code == 400
    assert finance_settings.current().invoice_footer == ""
    assert change(boss, clock, "ش" * INVOICE_FOOTER_MAX).status_code == 200


def test_the_release_before_the_column_still_makes_the_settings_row():
    """After a rollback the old code creates the row on first use, without naming a column it does not know."""
    with connection.cursor() as cursor:
        cursor.execute(
            "INSERT INTO finance_financesettings (id, created_at, updated_at, singleton, payment_terms_days, "
            "company_name, overdue_proposal_days, version) "
            "VALUES (gen_random_uuid(), now(), now(), true, 14, '', 30, 1)"
        )
    row = finance_settings.current()
    assert row.invoice_footer == "" and row.version == 1


# --- copied at issue ------------------------------------------------------------------------------------------------


def test_it_is_copied_into_the_snapshot_and_a_later_change_never_reaches_an_issued_invoice(boss, clock, capsys):
    put(FOOTER)
    platform = contracted(boss, clock, commission=None)
    invoice = issued(boss, clock, platform)
    assert json.loads(invoice.snapshot)["footer"] == FOOTER
    shown, email = read(boss, invoice), emailed(invoice)
    assert shown["footer"] == FOOTER and FOOTER in email.text and FOOTER in email.html

    for later in ("Another text.", ""):
        put(later)
        same = draft_of(platform)
        assert (same.snapshot, same.snapshot_sha256) == (invoice.snapshot, invoice.snapshot_sha256)
        assert read(boss, invoice) == shown and emailed(same) == email
    call_command("finance_verify_invoices")
    assert "0 failed" in capsys.readouterr().out


def test_an_invoice_issued_without_one_has_no_footer_ever(boss, clock):
    """No key at all: the same document as one issued before the setting existed."""
    platform = contracted(boss, clock, commission=None)
    invoice = issued(boss, clock, platform)
    assert "footer" not in json.loads(invoice.snapshot)
    shown, email = read(boss, invoice), emailed(invoice)
    assert shown["footer"] is None
    put(FOOTER)
    assert read(boss, invoice) == shown and emailed(draft_of(platform)) == email
    assert FOOTER not in email.text + email.html


def test_a_draft_has_no_footer_and_a_credit_note_carries_its_own(boss, clock):
    put(FOOTER)
    platform = contracted(boss, clock, commission=None)
    invoices.generate_drafts(kit.PERIOD)
    assert read(boss, draft_of(platform))["footer"] is None
    invoice = issued(boss, clock, platform)
    credit(boss, clock, invoice, 5)
    put("")
    credit(boss, clock, invoice, 6)
    with_footer, without = invoice.credit_notes.order_by("number")  # guard: unscoped-ok: test
    assert json.loads(with_footer.snapshot)["footer"] == FOOTER
    email = delivery.render_credit_note(with_footer.snapshot, "Example Seller Co")
    assert FOOTER in email.text and FOOTER in email.html
    assert "footer" not in json.loads(without.snapshot)
    email = delivery.render_credit_note(without.snapshot, "Example Seller Co")
    assert FOOTER not in email.text + email.html


# --- where it is rendered -------------------------------------------------------------------------------------------


def test_the_footer_only_adds_its_own_line_to_the_email(boss, clock):
    put(FOOTER)
    doc = json.loads(issued(boss, clock, contracted(boss, clock, commission=None)).snapshot)
    with_footer = delivery.render_invoice(invoices.canonical(doc), "Example Seller Co")
    del doc["footer"]
    without = delivery.render_invoice(invoices.canonical(doc), "Example Seller Co")
    assert with_footer.subject == without.subject
    assert with_footer.text == without.text.removesuffix("\n") + f"\n\n{FOOTER}\n"
    start = with_footer.html.index('<p class="mail-muted" dir="auto"')
    end = with_footer.html.index("</p>", start) + len("</p>")
    assert with_footer.html[:start] + with_footer.html[end:] == without.html


def test_the_sent_email_escapes_it(sender, boss, clock, company):
    company.invoice_footer = HOSTILE
    company.save()
    platform = contracted(boss, clock, commission=None)
    invoice, contact = send_kit.plain(platform, boss, clock)
    assert send_kit.send(sender, clock, invoice, contact).status_code == 201
    (message,) = mail.outbox
    html = message.alternatives[0][0]
    assert "<script" not in html and "<img" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html and "&amp; co" in html
    assert HOSTILE in message.body  # the text part is plain text
