"""Invoice delivery by email (design/finance.md §4.4, §11.3: FQ6 (1); PR F9): the email's body IS the invoice, in plain
text and HTML, with no attachment and no file (decision 22). Sent through the configured mail backend (SMTP in
production, the destination decision 18 already allows; ``notifications.services.send_email``), to one contact of the
client that the sender picks.

**Who.** ``finance.manage`` and a fresh step-up (purpose ``finance.send``), checked first and audited when refused.
Choosing the contact reads the client's contacts, so the sender also needs the client's contact permission as the
panel enforces it everywhere (``clients.view`` or ``clients.manage``, through ``for_user``): without it, 403
``contacts_hidden``. An invoice that carries a commission line also needs ``clients.business_metrics``, as issuing or
crediting it does (its total reveals the client's sales: §7.1).

**What.** An issued or overdue invoice (a draft: 409 ``not_issued``; a void one: 409 ``invoice_void``), or one of its
credit notes, rendered **from its issued snapshot only**, never from the live rows: a later change to the client's
name changes no email. The subject names the document and the seller, **never an amount** (§6.4, §9.4): "Invoice
INV-2027-0001 from <the company name of the finance Settings>". While that name is not set, nothing is sent (409
``company_name_missing``). The body has no image, no tracking pixel and no link at all.

**The record.** Every send is one ``InvoiceSend`` row (a resend too): the invoice, the credit note or none, the
contact's id, who, when and the outcome: ``sent``, or ``failed`` when the mail server refused the message or could not
be reached (the answer says so plainly; the server's words are dropped). Audited ``finance.invoice_sent`` with the
number and the contact's id: **never the address** (personal data, decision 20) and never an amount. No log line here
carries an address or an amount either.

Lock order (DEVELOPMENT.md, "Lock order"): the actor (step 1), the ``Client`` row (step 2b) and the invoice, then the
session (step 3) and the step-up. The email goes out after that transaction commits (no lock is held while the mail
server answers); the record and its audit event are written in a second, short transaction.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass

from django.db import transaction
from django.utils import timezone
from django.utils.html import escape

from accounts import services as accounts
from audit import services as audit
from fleet.models import CLIENT_READERS, ClientContact
from notifications import services as mail
from rbac import services as rbac

from . import finance_settings, invoices
from .exceptions import Conflict, Forbidden, Invalid, NotFound
from .models import MANAGE, CreditNote, Invoice, InvoiceSend

logger = logging.getLogger(__name__)

PURPOSE = "finance.send"  # the step-up purpose (accounts.services.STEP_UP_PURPOSES)
MASK = "•"  # •, as the panel masks a contact's address (crm.contacts.mask)
FAILED_TEXT = "The mail server refused the email or could not be reached: nothing was sent. Try again later."
Status = Invoice.Status


@dataclass(frozen=True)
class Email:
    subject: str
    text: str
    html: str


def masked(address: str) -> str:
    """The first character and the shape only: ``a•••@•••``."""
    return address[0] + MASK * 3 + "@" + MASK * 3 if address else ""


# --- the email, from the issued snapshot ----------------------------------------------------------------------------


def money(minor: int, exponent: int, currency: str) -> str:
    """``EGP 1,500.00`` from 150000 minor units (as the panel's ``formatMinor``): integer steps only, never a float."""
    whole, fraction = divmod(abs(minor), 10**exponent)
    text = f"{whole:,}" + (f".{fraction:0{exponent}d}" if exponent else "")
    return f"{currency} {'-' if minor < 0 else ''}{text}"


def _rows_html(rows: list[tuple[str, str]], *, strong_last: bool = False) -> str:
    cells = []
    for index, (label, value) in enumerate(rows):
        weight = "font-weight:bold;" if strong_last and index == len(rows) - 1 else ""
        cells.append(
            f'<tr><td style="padding:6px 12px 6px 0;border-bottom:1px solid #e5e7eb;{weight}">{escape(label)}</td>'
            f'<td style="padding:6px 0;border-bottom:1px solid #e5e7eb;text-align:right;white-space:nowrap;{weight}">'
            f"{escape(value)}</td></tr>"
        )
    table = '<table role="presentation" style="width:100%;border-collapse:collapse;font-size:14px">'
    return table + "".join(cells) + "</table>"


def _page(title: str, facts: list[tuple[str, str]], body_html: str, closing: str) -> str:
    """A whole HTML document: inline styles only, no image, no link, no script, nothing fetched from anywhere."""
    fact_rows = "".join(
        f'<tr><td style="padding:2px 12px 2px 0;color:#6b7280">{escape(label)}</td><td style="padding:2px 0">'
        f"{escape(value)}</td></tr>"
        for label, value in facts
    )
    return (
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
        f"<title>{escape(title)}</title></head>"
        '<body style="margin:0;padding:24px;background:#ffffff;color:#111827;'
        'font-family:Arial,Helvetica,sans-serif;font-size:14px;line-height:1.5">'
        '<div style="max-width:640px;margin:0 auto">'
        f'<h1 style="font-size:20px;margin:0 0 16px">{escape(title)}</h1>'
        f'<table role="presentation" style="border-collapse:collapse;margin-bottom:20px">{fact_rows}</table>'
        f"{body_html}"
        f'<p style="margin:20px 0 0;color:#374151">{escape(closing)}</p>'
        "</div></body></html>"
    )


def _text(title: str, facts: list[tuple[str, str]], rows: list[tuple[str, str]], closing: str) -> str:
    width = max(len(label) for label, _ in facts)
    lines = [title, "=" * len(title), ""]
    lines += [f"{label.ljust(width)}  {value}" for label, value in facts]
    lines.append("")
    lines += [f"{label}\n    {value}" for label, value in rows]
    lines += ["", closing, ""]
    return "\n".join(lines)


def render_invoice(snapshot_text: str, company: str) -> Email:
    """The invoice's email from its issued snapshot (``edtech-invoice/1``) and the seller's name. Nothing live."""
    doc = json.loads(snapshot_text)
    number, currency, places = doc["number"], doc["currency"], doc["exponent"]
    title = f"Invoice {number}"
    facts = [
        ("From", company),
        ("To", doc["client"]["name"]),
        ("Invoice number", number),
        ("Issued on", doc["issued_on"]),
        ("Due on", doc["due_on"]),
        ("Period", f"{doc['period_start']} to {doc['period_end']}"),
    ]
    rows = [(line["description"], money(line["amount_minor"], places, currency)) for line in doc["lines"]]
    rows.append(("Total", money(doc["total_minor"], places, currency)))
    closing = f"Please pay by {doc['due_on']}, quoting {number}. This email is the invoice: it has no attachment."
    return Email(
        subject=f"Invoice {number} from {company}",
        text=_text(title, facts, rows, closing),
        html=_page(title, facts, _rows_html(rows, strong_last=True), closing),
    )


def render_credit_note(snapshot_text: str, company: str) -> Email:
    """A credit note's email from its issued snapshot (``edtech-credit-note/1``) and the seller's name."""
    doc = json.loads(snapshot_text)
    number = doc["number"]
    title = f"Credit note {number}"
    facts = [
        ("From", company),
        ("To", doc["client"]["name"]),
        ("Credit note number", number),
        ("Issued on", doc["issued_on"]),
        ("Against invoice", doc["invoice"]["number"]),
        ("Reason", doc["reason"]),
    ]
    rows = [("Amount credited", money(doc["amount_minor"], doc["exponent"], doc["currency"]))]
    closing = f"This credits invoice {doc['invoice']['number']}. This email is the credit note: it has no attachment."
    return Email(
        subject=f"Credit note {number} from {company}",
        text=_text(title, facts, rows, closing),
        html=_page(title, facts, _rows_html(rows, strong_last=True), closing),
    )


# --- who may send, and to whom --------------------------------------------------------------------------------------


def _require(permissions: dict) -> None:
    if MANAGE not in permissions:
        raise Forbidden(f"You need the {MANAGE} permission.", "permission_denied")


@audit.refusals("finance.invoice_sent", target_type="invoice")
def may_send(actor, *, request=None) -> None:
    """Checked by the view before it reads the request: a refused caller gets 403 (audited), never a 400 or a 404."""
    _require(rbac.effective_permissions(actor))


def _contact_reader(permissions: dict) -> str:
    key = next((key for key in CLIENT_READERS if key in permissions), None)
    if key is None:
        raise Forbidden(
            "You need the clients.view permission to see this client's contacts and choose who receives it.",
            "contacts_hidden",
        )
    return key


def _contacts(actor, permissions: dict, client_id):
    key = _contact_reader(permissions)
    return ClientContact.objects.for_user(actor, key).filter(client_id=client_id).exclude(email="")


def recipients(actor, invoice_id) -> list[dict]:
    """The contacts of the invoice's client that have an email address, each masked: what the Send dialog offers."""
    permissions = rbac.effective_permissions(actor)
    _require(permissions)
    client_id = Invoice.objects.for_user(actor, MANAGE).filter(pk=invoice_id).values_list("client_id", flat=True)
    client_id = client_id.first()
    if client_id is None:
        raise NotFound("This invoice does not exist.", "not_found")
    return [
        {"id": str(row.pk), "name": row.name, "role_label": row.role_label, "email": masked(row.email)}
        for row in _contacts(actor, permissions, client_id).order_by("name", "id")
    ]


# --- send -----------------------------------------------------------------------------------------------------------


def _document(invoice: Invoice, credit_note_id) -> CreditNote | None:
    if invoice.status == Status.DRAFT:
        raise Conflict("Only an issued invoice is sent: issue this draft first.", "not_issued")
    if invoice.status == Status.VOID:
        raise Conflict("This invoice is void: it is not sent.", "invoice_void")
    if credit_note_id is None:
        return None
    # guard: unscoped-ok: a credit note of the locked invoice; the caller holds finance.manage (scope all)
    note = CreditNote.objects.filter(pk=credit_note_id, invoice=invoice).first()
    if note is None:
        raise NotFound("This credit note does not exist.", "not_found")
    return note


@audit.refusals("finance.invoice_sent", target_type="invoice")
def send(actor, invoice_id, *, contact_id, credit_note_id=None, request=None) -> InvoiceSend:
    """Emails an issued invoice (or one of its credit notes, ``credit_note_id``) to one of its client's contacts, and
    records the send. A mail server that refuses or cannot be reached gives a ``failed`` record, not an error."""
    with transaction.atomic():
        actor, permissions = rbac.lock_actor(actor)
        _require(permissions)
        client, invoice = invoices._locked_invoice(invoice_id)
        note = _document(invoice, credit_note_id)
        invoices._require_sales_if_commission(permissions, invoice)
        contact = _contacts(actor, permissions, client.pk).filter(pk=contact_id).first()
        if contact is None:
            raise Invalid("Choose one of this client's contacts that has an email address.", "invalid_contact")
        company = finance_settings.current().company_name
        if not company:
            raise Conflict(
                "Set the company name in the finance settings first: the email names the seller.",
                "company_name_missing",
            )
        rbac.require_session(actor, request)
        accounts.require_step_up(getattr(request, "staff_session", None), PURPOSE)
    # the step-up is spent; from here on the outcome is recorded whatever the mail server says
    email = render_credit_note(note.snapshot, company) if note else render_invoice(invoice.snapshot, company)
    number = note.number if note else invoice.number
    try:
        mail.send_email(contact.email, email.subject, email.text, email.html)
        outcome = InvoiceSend.Outcome.SENT
    except mail.MailFailed:
        outcome = InvoiceSend.Outcome.FAILED
        logger.warning("%s was not emailed: the mail server refused it or could not be reached", number)
    with transaction.atomic(), audit.batch():
        # guard: unscoped-ok: the record of the send just made by a finance.manage holder
        row = InvoiceSend.objects.create(
            invoice=invoice,
            credit_note=note,
            contact_id=contact.pk,
            sent_by=actor,
            sent_at=timezone.now(),
            outcome=outcome,
        )
        audit.record(
            "finance.invoice_sent",
            actor=actor,
            target_type="invoice",
            target_id=invoice.pk,
            request=request,
            details={
                "send_id": str(row.pk),
                "invoice_id": str(invoice.pk),
                "client_id": str(client.pk),
                "number": invoice.number,
                "credit_note_number": note.number if note else None,
                "contact_id": str(contact.pk),
                "result": outcome,
            },
        )
    return row


def send_data(row: InvoiceSend) -> dict:
    return {
        "id": str(row.pk),
        "credit_note": str(row.credit_note_id) if row.credit_note_id else None,
        "contact": str(row.contact_id),
        "sent_by": row.sent_by.name if row.sent_by_id else None,
        "sent_at": row.sent_at,
        "outcome": row.outcome,
        "message": FAILED_TEXT if row.outcome == InvoiceSend.Outcome.FAILED else None,
    }
