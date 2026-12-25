"""The seller's name on an invoice: the finance Settings' company name, copied into the snapshot at issue. A later
rename never reaches an issued invoice; one issued without the name in its snapshot keeps using the Settings' name."""

from __future__ import annotations

import json

import pytest
from django.core import mail
from django.core.management import call_command

from finance import finance_settings, invoices
from finance.exceptions import Invalid

from . import test_invoice_send as send_kit
from . import test_invoices as kit
from .test_invoices import contracted, draft_of, read

boss = kit.boss
today = kit.today
_forget_keys = kit._forget_keys
sender = send_kit.sender

pytestmark = pytest.mark.django_db

OLD, NEW = "First Seller Co", "Second Seller Co"


def name(text: str) -> None:
    row = finance_settings.current()
    row.company_name = text
    row.save()


def test_the_name_is_copied_at_issue_and_a_rename_never_reaches_an_issued_invoice(sender, boss, clock, capsys):
    name(OLD)
    platform = contracted(boss, clock, commission=None)
    invoice, contact = send_kit.plain(platform, boss, clock)
    assert json.loads(invoice.snapshot)["seller"] == {"name": OLD}
    shown = read(boss, invoice)
    assert shown["seller_name"] == OLD
    for later in (NEW, ""):  # even when the Settings hold no name any more
        name(later)
        assert send_kit.send(sender, clock, invoice, contact).status_code == 201
        message = mail.outbox[-1]
        html = message.alternatives[0][0]
        assert message.subject == f"Invoice {invoice.number} from {OLD}"
        assert OLD in message.body and OLD in html and NEW not in message.body + html
        assert read(boss, invoice)["seller_name"] == OLD
        assert draft_of(platform).snapshot_sha256 == invoice.snapshot_sha256
    call_command("finance_verify_invoices")
    assert "0 failed" in capsys.readouterr().out


def test_an_invoice_issued_without_a_name_keeps_using_the_settings_one(sender, boss, clock):
    """No key at all: the same document as one issued before the snapshot held the name."""
    platform = contracted(boss, clock, commission=None)
    invoice, contact = send_kit.plain(platform, boss, clock)
    assert "seller" not in json.loads(invoice.snapshot)
    assert read(boss, invoice)["seller_name"] is None
    refused = send_kit.send(sender, clock, invoice, contact)
    assert refused.status_code == 409 and refused.json()["code"] == "company_name_missing"
    name(NEW)
    assert send_kit.send(sender, clock, invoice, contact).status_code == 201
    assert mail.outbox[-1].subject == f"Invoice {invoice.number} from {NEW}"
    assert read(boss, invoice)["seller_name"] is None


def test_a_draft_names_no_seller_yet(boss, clock):
    name(OLD)
    platform = contracted(boss, clock, commission=None)
    invoices.generate_drafts(kit.PERIOD)
    assert read(boss, draft_of(platform))["seller_name"] is None


@pytest.mark.parametrize("field", ["company_name", "invoice_footer"])
def test_the_sellers_texts_are_one_visible_line(field):
    def checked(text):
        return finance_settings._checked({field: text})[field]

    # NEL, line and paragraph separators, an override and an isolate, a C1 control, and nothing but invisible characters
    for code in (0x85, 0x2028, 0x2029, 0x202E, 0x2066, 0x9B):
        with pytest.raises(Invalid):
            checked(f"First{chr(code)}Seller")
    for text in (chr(0x200B), f" {chr(0x200D)}{chr(0xFEFF)} "):
        with pytest.raises(Invalid):
            checked(text)
    arabic = f"شركت{chr(0x200C)}مثال {chr(0x200F)}(تجريبي) 😀"  # a joiner and a direction mark belong to the text
    assert checked(f" {arabic} ") == arabic
    assert checked("") == checked("   ") == ""


def test_one_invoice_takes_its_terms_footer_and_name_from_one_moment(boss, clock, monkeypatch):
    """Also while someone changes the Settings: here every read finds other values."""
    platform = contracted(boss, clock, commission=None)
    invoices.generate_drafts(kit.PERIOD)
    draft, real, reads = draft_of(platform), finance_settings.current, []

    def changing():
        row, n = real(), len(reads) + 1
        reads.append(n)
        row.payment_terms_days, row.invoice_footer, row.company_name = 20 + n, f"Footer {n}", f"Seller {n}"
        return row

    monkeypatch.setattr(invoices.finance_settings, "current", changing)
    assert kit.issue(boss, clock, draft).status_code == 200
    doc = json.loads(draft_of(platform).snapshot)
    n = doc["payment_terms_days"] - 20
    assert n in reads and (doc["footer"], doc["seller"]["name"]) == (f"Footer {n}", f"Seller {n}")
