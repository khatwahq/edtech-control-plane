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
contact's id, who, when and the outcome. The row is written **before** the email goes out, as ``sending``, in the
transaction that checks the caller and spends the step-up, with its audit event ``finance.invoice_send_started``. After
the attempt a second, short transaction moves it once to ``sent``, or to ``failed`` when the mail server refused the
message or could not be reached (the answer says so plainly; the server's words are dropped), with its audit event
``finance.invoice_sent`` (``result``). A crash between the two leaves a ``sending`` row: shown as "Sending" for a few
minutes, then as not confirmed, so staff check the mailbox; never an email with no record. The audit events carry the
number and the contact's id: **never the address** (personal data, decision 20) and never an amount. No log line here
carries an address or an amount either.

Lock order (DEVELOPMENT.md, "Lock order"): the actor (step 1), the ``Client`` row (step 2b) and the invoice, then the
session (step 3) and the step-up; the audit head last (``audit.batch``). The email goes out after that transaction
commits (no lock is held while the mail server answers); the second transaction locks the send row only.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from datetime import date, timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from accounts import services as accounts
from audit import services as audit
from core.email import document_html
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
# a send still ``sending`` after this long was cut short (the process stopped between the email and its record)
SENDING_FOR = timedelta(minutes=5)
UNKNOWN_TEXT = (
    "Not confirmed: the panel stopped before it recorded how this send went. Check the mailbox before sending again."
)
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
MONTHS_AR = (
    "يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو",
    "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر",
)  # fmt: skip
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


def day(iso: str, lang: str = "en") -> str:
    """``30 Nov 2026`` from ``2026-11-30``: the day in words, whatever the server's locale."""
    value = date.fromisoformat(iso)
    months = MONTHS_AR if lang == "ar" else MONTHS
    return f"{value.day} {months[value.month - 1]} {value.year}"


_ISO_DAY = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
_ITEM_PERIOD = re.compile(r", (\d{4}-\d{2}-\d{2} to \d{4}-\d{2}-\d{2})$")


def in_words(text: str, lang: str = "en") -> str:
    """A line's description with each ISO day in it in words (the generated lines name their span: "Base fee, Plan,
    2026-11-01 to 2026-11-30"). The email only: the issued snapshot and the panel keep the text as issued."""

    def word(match: re.Match) -> str:
        try:
            return day(match.group(), lang)
        except ValueError:  # not a real day: left as written
            return match.group()

    if lang == "ar":
        text = _ITEM_PERIOD.sub(lambda m: "، " + m[1].replace(" to ", " إلى "), text)
    return _ISO_DAY.sub(word, text)


def _text(title: str, facts: list[tuple[str, str]], rows: list[tuple[str, str]], closing: str, lang: str) -> str:
    width = max(len(label) for label, _ in facts)
    lines = [title, "=" * len(title), ""]
    # columns do not line up in right-to-left text: "label: value" there
    lines += [f"{label}: {value}" if lang == "ar" else f"{label.ljust(width)}  {value}" for label, value in facts]
    lines.append("")
    lines += [f"{label}\n    {value}" for label, value in rows]
    lines += ["", closing, ""]
    return "\n".join(lines)


def render_invoice(snapshot_text: str, company: str) -> Email:
    """The invoice's email from its issued snapshot (``edtech-invoice/1``) and the seller's name. Nothing live. In the
    mail's default language (Arabic); a line's description stays as it was issued."""
    lang = settings.MAIL_DEFAULT_LANGUAGE
    ar = lang == "ar"
    doc = json.loads(snapshot_text)
    number, currency, places = doc["number"], doc["currency"], doc["exponent"]
    title = f"فاتورة {number}" if ar else f"Invoice {number}"
    due = day(doc["due_on"], lang)
    start, end = day(doc["period_start"], lang), day(doc["period_end"], lang)
    period = f"من {start} إلى {end}" if ar else f"{start} to {end}"
    labels = (
        ("من", "إلى", "رقم الفاتورة", "تاريخ الإصدار", "تاريخ الاستحقاق", "الفترة")
        if ar
        else ("From", "To", "Invoice number", "Issued on", "Due on", "Period")
    )
    values = (company, doc["client"]["name"], number, day(doc["issued_on"], lang), due, period)
    facts = list(zip(labels, values, strict=True))
    rows, items, periods = [], [], []
    for line in doc["lines"]:
        description = line["description"]
        label = in_words(description, lang)
        amount = money(line["amount_minor"], places, currency)
        rows.append((label, amount))
        match = _ITEM_PERIOD.search(description)
        items.append((in_words(description[: match.start()], lang) if match else label, amount))
        span = in_words(match[1], lang) if match else ""
        periods.append(span.replace(" to ", " إلى ") if ar else span)
    total = ("الإجمالي" if ar else "Total", money(doc["total_minor"], places, currency))
    rows.append(total)
    items.append(total)
    if ar:
        closing_detail = "الإيميل ده هو الفاتورة: مفيش مرفقات."
        pay = f"برجاء السداد قبل {due}."
        closing = f"برجاء السداد قبل {due} مع ذكر رقم الفاتورة {number}. {closing_detail}"
        subject, subtitle = f"فاتورة {number} من {company}", f"فاتورتكم عن الفترة {period}."
    else:
        closing_detail = "This email is the invoice: it has no attachment."
        pay = f"Please pay by {due}."
        closing = f"Please pay by {due}, quoting {number}. {closing_detail}"
        subject, subtitle = f"Invoice {number} from {company}", f"Your invoice for the period {period}."
    return Email(
        subject=subject,
        text=_text(title, facts, rows, closing, lang),
        html=document_html(
            title,
            facts,
            items,
            pay,
            sender=company,
            lang=lang,
            kind="فاتورة شهرية" if ar else "Monthly invoice",
            subtitle=subtitle,
            periods=periods,
            closing_detail=closing_detail,
        ),
    )


def render_credit_note(snapshot_text: str, company: str) -> Email:
    """A credit note's email from its issued snapshot (``edtech-credit-note/1``) and the seller's name."""
    lang = settings.MAIL_DEFAULT_LANGUAGE
    ar = lang == "ar"
    doc = json.loads(snapshot_text)
    number, against = doc["number"], doc["invoice"]["number"]
    title = f"إشعار دائن {number}" if ar else f"Credit note {number}"
    labels = (
        ("من", "إلى", "رقم الإشعار", "تاريخ الإصدار", "على الفاتورة", "السبب")
        if ar
        else ("From", "To", "Credit note number", "Issued on", "Against invoice", "Reason")
    )
    values = (company, doc["client"]["name"], number, day(doc["issued_on"], lang), against, doc["reason"])
    facts = list(zip(labels, values, strict=True))
    amount = money(doc["amount_minor"], doc["exponent"], doc["currency"])
    rows = [("المبلغ المخصوم" if ar else "Amount credited", amount)]
    subtitle = f"الإشعار ده بيخصم من الفاتورة {against}." if ar else f"This credits invoice {against}."
    closing = (
        "الإيميل ده هو الإشعار الدائن: مفيش مرفقات." if ar else "This email is the credit note: it has no attachment."
    )
    return Email(
        subject=f"إشعار دائن {number} من {company}" if ar else f"Credit note {number} from {company}",
        text=_text(title, facts, rows, f"{subtitle} {closing}", lang),
        html=document_html(
            title,
            facts,
            rows,
            closing,
            sender=company,
            lang=lang,
            kind="إشعار دائن" if ar else "Credit note",
            subtitle=subtitle,
        ),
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


def _details(row: InvoiceSend, invoice: Invoice, note: CreditNote | None) -> dict:
    return {
        "send_id": str(row.pk),
        "invoice_id": str(invoice.pk),
        "client_id": str(invoice.client_id),
        "number": invoice.number,
        "credit_note_number": note.number if note else None,
        "contact_id": str(row.contact_id),
    }


@audit.refusals("finance.invoice_sent", target_type="invoice")
def send(actor, invoice_id, *, contact_id, credit_note_id=None, request=None) -> InvoiceSend:
    """Emails an issued invoice (or one of its credit notes, ``credit_note_id``) to one of its client's contacts, and
    records the send: ``sending`` before the email goes out, then ``sent``, or ``failed`` when the mail server refuses
    or cannot be reached (a record, not an error)."""
    with transaction.atomic(), audit.batch():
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
        email = render_credit_note(note.snapshot, company) if note else render_invoice(invoice.snapshot, company)
        rbac.require_session(actor, request)
        accounts.require_step_up(getattr(request, "staff_session", None), PURPOSE)
        # the record comes first: once this commits, a send that dies half-way still shows as ``sending``
        # guard: unscoped-ok: the record of the send this finance.manage holder is making
        row = InvoiceSend.objects.create(
            invoice=invoice,
            credit_note=note,
            contact_id=contact.pk,
            sent_by=actor,
            sent_at=timezone.now(),
            outcome=InvoiceSend.Outcome.SENDING,
        )
        audit.record(
            "finance.invoice_send_started",
            actor=actor,
            target_type="invoice",
            target_id=invoice.pk,
            request=request,
            details=_details(row, invoice, note),
        )
    # the step-up is spent and the record committed; the mail server is called with no lock held
    number = note.number if note else invoice.number
    try:
        mail.send_email(contact.email, email.subject, email.text, email.html)
        outcome = InvoiceSend.Outcome.SENT
    except mail.MailFailed:
        outcome = InvoiceSend.Outcome.FAILED
        logger.warning("%s was not emailed: the mail server refused it or could not be reached", number)
    with transaction.atomic(), audit.batch():
        row.settle(outcome)
        audit.record(
            "finance.invoice_sent",
            actor=actor,
            target_type="invoice",
            target_id=invoice.pk,
            request=request,
            details={**_details(row, invoice, note), "result": outcome},
        )
    return row


def _message(row: InvoiceSend) -> str | None:
    if row.outcome == InvoiceSend.Outcome.FAILED:
        return FAILED_TEXT
    if row.outcome == InvoiceSend.Outcome.SENDING and timezone.now() - row.sent_at > SENDING_FOR:
        return UNKNOWN_TEXT
    return None


def send_data(row: InvoiceSend) -> dict:
    return {
        "id": str(row.pk),
        "credit_note": str(row.credit_note_id) if row.credit_note_id else None,
        "contact": str(row.contact_id),
        "sent_by": row.sent_by.name if row.sent_by_id else None,
        "sent_at": row.sent_at,
        "outcome": row.outcome,
        "message": _message(row),
    }
