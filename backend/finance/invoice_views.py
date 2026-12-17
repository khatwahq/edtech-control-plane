"""Settings and invoices API, PR F5a (design/finance.md §1.2, §4, §7, §11). No screen uses it yet (F5b, F7).

| Route | GET | POST / PATCH |
| --- | --- | --- |
| ``/api/finance/settings/`` | the finance Settings | PATCH: change them (step-up ``finance.settings``) |
| ``/api/finance/invoices/`` | invoices (``?client=<id>``, ``?period=YYYY-MM``, ``?status=``) | build a month's draft |
| ``/api/finance/invoices/<id>/`` | one invoice, its lines and credit notes | |
| ``/api/finance/invoices/<id>/rebuild/`` | | rebuild a draft |
| ``/api/finance/invoices/<id>/adjustments/`` | | add a signed amount to a draft |
| ``/api/finance/invoices/<id>/issue/`` | | issue a draft (number, due date, snapshot) |
| ``/api/finance/invoices/<id>/void/`` | | void an issued invoice (its number kept) |
| ``/api/finance/invoices/<id>/credit-notes/`` | | issue a credit note |
| ``/api/finance/invoices/<id>/recipients/`` | the client's contacts with an email, masked (PR F9) | |
| ``/api/finance/invoices/<id>/send/`` | | email the invoice or a credit note of it (PR F9) |
| ``/api/finance/suspension-proposals/<alert id>/dismiss/`` | | an Owner sets a suspension proposal aside (PR F6) |

Reading needs ``finance.view`` (or ``finance.manage``), through ``for_user``: no other permission reads any of this.
A commission line's amount and basis (the client's gross sales and student count), the totals that would reveal it,
and the issued snapshot are the client's business numbers: shown only with ``clients.business_metrics`` as well
(design/finance.md §7.1, decision 33 (3)); without it the answer says ``"commission": "hidden"``. Every write needs
``finance.manage`` and a fresh step-up (``finance.invoice``; the Settings: ``finance.settings``; a send:
``finance.send``), checked first, before the request is read or anything looked up (a refused caller gets 403,
audited, never a 400 or a 404). Dismissing a suspension proposal is the Owner role's alone (``finance.overdue``): no
permission is enough, and it needs no step-up (design/finance.md §5 asks for none; it moves no money). The proposal
itself is read on the Alerts page (``/api/alerts/``, Owners only).
"""

from __future__ import annotations

from django.db.models import Prefetch
from rest_framework import status
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from notifications.models import Alert
from rbac import services as rbac

from . import commission, delivery, finance_settings, invoices, overdue, payment_links, settlement
from .exceptions import StaleVersion
from .models import READERS, CreditNote, FinanceSettings, Invoice, InvoiceLine, InvoiceSend, PaymentLink
from .serializers import (
    AdjustSerializer,
    BuildDraftSerializer,
    CreditSerializer,
    DismissProposalSerializer,
    InvoiceVersionSerializer,
    SendSerializer,
    SettingsInput,
    VoidSerializer,
)
from .server_costs import cairo_today, exponent, parse_month
from .views import COMMISSION_NUMBERS, _is_uuid

BUSINESS = "clients.business_metrics"
PAGE = 200


class _HoldsReader(BasePermission):
    def has_permission(self, request, view):
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            return True  # a write: the view's first call decides, and audits a refusal
        held = rbac.effective_permissions(request.user)
        return any(key in held for key in READERS)


def _reader(user) -> str:
    held = rbac.effective_permissions(user)
    return next((key for key in READERS if key in held), READERS[0])


class _View(APIView):
    def get_permissions(self):
        return [IsAuthenticated(), _HoldsReader()]


def _valid(serializer_class, request) -> dict:
    serializer = serializer_class(data=request.data)
    serializer.is_valid(raise_exception=True)
    return dict(serializer.validated_data)


# --- Settings ---------------------------------------------------------------------------------------------------------


def _settings_data(row: FinanceSettings, sales: bool) -> dict:
    """The Settings. The default commission terms' numbers, like a contract's, come only with
    ``clients.business_metrics`` too (Supervisor, 16 Dec 00:05): without it they are left out (the model and the
    currency stay) and ``commission`` says ``"hidden"``."""
    terms = finance_settings.default_terms(row)
    if terms is not None and not sales:
        terms = {key: value for key, value in terms.items() if key not in COMMISSION_NUMBERS}
    return {
        "commission": "shown" if sales else "hidden",
        "commission_terms": terms,
        "student_count_source": row.student_count_source,
        "payment_terms_days": row.payment_terms_days,
        "overdue_proposal_days": row.overdue_proposal_days,
        "company_name": row.company_name or None,
        "version": row.version,
        "updated_at": row.updated_at,
    }


class SettingsView(_View):
    def get(self, request):
        finance_settings.current()  # made on first read
        row = FinanceSettings.objects.for_user(request.user, _reader(request.user)).get(singleton=True)
        return Response(_settings_data(row, BUSINESS in rbac.effective_permissions(request.user)))

    def patch(self, request):
        finance_settings.may_change(request.user, request=request._request)
        sales = BUSINESS in rbac.effective_permissions(request.user)
        if "commission_terms" in request.data and not sales:
            # a writer who cannot read the numbers could blank or overwrite them unseen: they stay as they are.
            # Before validation: a refusal is a 403, audited, never a 400 (even for malformed terms)
            finance_settings.refuse_terms(request.user, request=request._request)
        data = _valid(SettingsInput, request)
        version = data.pop("version", None)
        if "commission_terms" in data and data["commission_terms"] is not None:
            data["commission_terms"] = dict(data["commission_terms"])
        try:
            row = finance_settings.change(request.user, changes=data, version=version, request=request._request)
        except StaleVersion as exc:
            exc.extra = {"version": finance_settings.current().version}
            raise
        return Response(_settings_data(row, sales))


# --- invoices ---------------------------------------------------------------------------------------------------------


def _line_data(line: InvoiceLine, sales: bool) -> dict:
    hidden = line.kind == InvoiceLine.Kind.COMMISSION and not sales
    return {
        "position": line.position,
        "kind": line.kind,
        "description": line.description,
        "amount_minor": None if hidden else line.amount_minor,
        "basis": None if hidden else line.basis,
        "adjustment": str(line.adjustment_id) if line.adjustment_id else None,
    }


def _credit_data(note: CreditNote, hide_totals: bool) -> dict:
    return {
        "id": str(note.pk),
        "number": note.number,
        "issued_on": note.issued_on,
        # a full credit note equals the invoice's total, which is hidden then (it reveals the commission)
        "amount_minor": None if hide_totals else note.amount_minor,
        "currency": note.currency,
        "reason": note.reason,
        "snapshot_sha256": note.snapshot_sha256,
    }


def _link_data(link: PaymentLink, hide_totals: bool) -> dict:
    payment = link.payment
    return {
        "id": str(link.pk),
        "payment": str(payment.pk),
        "received_on": payment.received_on,
        "method": payment.method,
        "reference": payment.reference or None,
        # a payment's amount, with the others', would give a fully paid invoice's total, which is hidden then
        "amount_minor": None if hide_totals else payment.amount_minor,
        "currency": payment.currency,
        "reversed": payment_links._reversed(payment),
        "linked_at": link.linked_at,
    }


def _paid_data(row: Invoice, hide_totals: bool) -> dict:
    """What has been paid, computed from the linked payments that are not reversed (``finance.settlement``) and never
    stored. Left out (``None``) when the total is hidden: a paid state and its sums would give the total away."""
    if row.status not in invoices.LIVE or hide_totals:
        return {"payment_status": None, "paid_minor": None, "outstanding_minor": None}
    credited, paid, outstanding = payment_links.owed(row)
    return {
        "payment_status": settlement.payment_state(row.total_minor, credited, paid),
        "paid_minor": paid,
        "outstanding_minor": outstanding,
    }


def _nothing_owed(row: Invoice) -> bool:
    """A live invoice that something paid and that owes nothing now (credit notes and payments cover its total)."""
    if row.status not in invoices.LIVE:
        return False
    _, paid, outstanding = payment_links.owed(row)
    return outstanding == 0 and paid > 0


def _invoice_data(row: Invoice, sales: bool, *, detail: bool = False) -> dict:
    lines = row.scoped_lines
    has_commission = any(line.kind == InvoiceLine.Kind.COMMISSION for line in lines)
    hide_totals = has_commission and not sales
    paid = _paid_data(row, hide_totals)
    # paid: no longer overdue. The same rule when the totals are hidden: only whether anything is owed is read (a flag,
    # never a sum), so days_overdue stops counting without the commission-bearing amounts leaving
    nothing_owed = _nothing_owed(row)
    notes = list(row.commission_notes)
    data = {
        "id": str(row.pk),
        "client": {"id": str(row.client_id), "name": row.client.name, "slug": row.client.slug},
        "contract_version": str(row.contract_version_id),
        "period": f"{row.period:%Y-%m}",
        "period_start": row.period_start,
        "period_end": row.period_end,
        "number": row.number,
        "status": row.status,
        "currency": row.currency,
        "exponent": exponent(row.currency),
        "subtotal_minor": None if hide_totals else row.subtotal_minor,
        "total_minor": None if hide_totals else row.total_minor,
        "commission": ("hidden" if hide_totals else "shown") if has_commission else "none",
        "commission_notes": [{"code": code, "text": commission.REASONS.get(code, code)} for code in notes],
        "report": (
            {"id": str(row.monthly_report_id), "version": row.monthly_report.version} if row.monthly_report_id else None
        ),
        "newer_data": row.newer_data,
        "edited_at": row.edited_at,
        "built_at": row.built_at,
        "issued_on": row.issued_on,
        "due_on": row.due_on,
        "payment_terms_days": row.payment_terms_days,
        "days_overdue": 0 if nothing_owed else invoices.days_overdue(row, cairo_today()),
        **paid,
        "payments": [_link_data(link, hide_totals) for link in row.scoped_links],
        "snapshot_sha256": row.snapshot_sha256 or None,
        "voided_at": row.voided_at,
        "void_reason": row.void_reason or None,
        "void_reason_code": row.void_reason_code or None,
        "version": row.version,
        "lines": [_line_data(line, sales) for line in lines],
        "credit_notes": [_credit_data(note, hide_totals) for note in row.scoped_credit_notes],
    }
    if detail:
        # the issued content as issued (seller-side and client names, lines, totals): business numbers
        data["snapshot"] = (row.snapshot or None) if sales else None
    return data


def _readable(user):
    reader = _reader(user)
    return (
        Invoice.objects.for_user(user, reader)
        .select_related("client", "monthly_report")
        .prefetch_related(
            Prefetch("lines", queryset=InvoiceLine.objects.for_user(user, reader), to_attr="scoped_lines"),
            Prefetch("credit_notes", queryset=CreditNote.objects.for_user(user, reader), to_attr="scoped_credit_notes"),
            Prefetch(
                "payment_links",
                queryset=PaymentLink.objects.for_user(user, reader)
                .filter(unlinked_at__isnull=True)
                .select_related("payment", "payment__reversed_by"),
                to_attr="scoped_links",
            ),
        )
    )


def _one(user, pk) -> dict:
    row = _readable(user).filter(pk=pk).first()
    if row is None:
        raise NotFound
    data = _invoice_data(row, BUSINESS in rbac.effective_permissions(user), detail=True)
    sends = InvoiceSend.objects.for_user(user, _reader(user)).filter(invoice=row).select_related("sent_by")
    data["sends"] = [delivery.send_data(send) for send in sends.order_by("-sent_at", "-id")]  # PR F9: newest first
    return data


def _uuid_param(request, name: str):
    value = request.query_params.get(name)
    if value is not None and not _is_uuid(value):
        raise ValidationError({name: [f"Give a {name} id."]})
    return value


class InvoiceListView(_View):
    def get(self, request):
        rows = _readable(request.user)
        if (client := _uuid_param(request, "client")) is not None:
            rows = rows.filter(client_id=client)
        if (period := request.query_params.get("period")) is not None:
            try:
                rows = rows.filter(period=parse_month(period))
            except ValueError:
                raise ValidationError({"period": ["Give a month as YYYY-MM."]}) from None
        if (wanted := request.query_params.get("status")) is not None:
            if wanted not in Invoice.Status.values:
                raise ValidationError({"status": ["Give a known status."]})
            rows = rows.filter(status=wanted)
        sales = BUSINESS in rbac.effective_permissions(request.user)
        page = list(rows.order_by("-period", "client__name", "-created_at")[: PAGE + 1])
        return Response({"results": [_invoice_data(row, sales) for row in page[:PAGE]], "more": len(page) > PAGE})

    def post(self, request):
        invoices.may_build(request.user, request=request._request)
        data = _valid(BuildDraftSerializer, request)
        invoice = invoices.build_draft(
            request.user, client_id=data["client"], period=parse_month(data["period"]), request=request._request
        )
        return Response(_one(request.user, invoice.pk), status=status.HTTP_201_CREATED)


class InvoiceDetailView(_View):
    def get(self, request, pk):
        return Response(_one(request.user, pk))


class _InvoiceWrite(_View):
    gate = staticmethod(invoices.may_build)
    serializer = InvoiceVersionSerializer
    created = False

    def change(self, request, pk, data: dict):
        raise NotImplementedError

    def post(self, request, pk):
        type(self).gate(request.user, request=request._request)
        data = _valid(self.serializer, request)
        try:
            self.change(request, pk, data)
        except StaleVersion as exc:
            # guard: unscoped-ok: the invoice named in the URL; the caller passed the finance.manage check above
            current = Invoice.objects.filter(pk=pk).values_list("version", flat=True).first()
            if current is not None:
                exc.extra = {"version": current}
            raise
        return Response(_one(request.user, pk), status=status.HTTP_201_CREATED if self.created else status.HTTP_200_OK)


class InvoiceRebuildView(_InvoiceWrite):
    gate = staticmethod(invoices.may_build)

    def change(self, request, pk, data):
        invoices.rebuild_draft(request.user, pk, version=data.get("version"), request=request._request)


class InvoiceAdjustView(_InvoiceWrite):
    gate = staticmethod(invoices.may_adjust)
    serializer = AdjustSerializer
    created = True

    def change(self, request, pk, data):
        invoices.adjust(
            request.user,
            pk,
            amount_minor=data["amount_minor"],
            reason=data["reason"],
            version=data.get("version"),
            request=request._request,
        )


class InvoiceIssueView(_InvoiceWrite):
    gate = staticmethod(invoices.may_issue)

    def change(self, request, pk, data):
        invoices.issue(request.user, pk, version=data.get("version"), request=request._request)


class InvoiceVoidView(_InvoiceWrite):
    gate = staticmethod(invoices.may_void)
    serializer = VoidSerializer

    def change(self, request, pk, data):
        invoices.void(
            request.user,
            pk,
            reason=data["reason"],
            reason_code=data["reason_code"],
            version=data.get("version"),
            request=request._request,
        )


class InvoiceCreditView(_InvoiceWrite):
    gate = staticmethod(invoices.may_credit)
    serializer = CreditSerializer
    created = True

    def change(self, request, pk, data):
        invoices.credit(
            request.user,
            pk,
            amount_minor=data["amount_minor"],
            reason=data["reason"],
            version=data.get("version"),
            request=request._request,
        )


class InvoicePaymentOptionsView(_View):
    """PR F4b: the payments that may be linked to this invoice, oldest first (the day received, then recorded): the
    client's payments in its currency that are not reversed and not linked yet. ``fits`` says whether the payment is no
    more than what is still owed (the server refuses ``would_overpay`` otherwise); ``locked`` means the invoice carries
    a commission line and the reader lacks the business numbers, so no sum is given and the link is refused."""

    def get(self, request, pk):
        row = _readable(request.user).filter(pk=pk).first()
        if row is None:
            raise NotFound
        permissions = rbac.effective_permissions(request.user)
        hidden = (
            any(line.kind == InvoiceLine.Kind.COMMISSION for line in row.scoped_lines) and BUSINESS not in permissions
        )
        open_ = row.status in invoices.LIVE
        _, _, outstanding = payment_links.owed(row)
        found = payment_links.linkable_payments(request.user, permissions, row) if open_ and outstanding > 0 else []
        results = [
            {
                "id": str(pay.pk),
                "received_on": pay.received_on,
                "method": pay.method,
                "reference": pay.reference or None,
                "note": pay.note,
                "amount_minor": pay.amount_minor,
                "currency": pay.currency,
                "exponent": exponent(pay.currency),
                "fits": None if hidden else pay.amount_minor <= outstanding,
            }
            for pay in found
        ]
        suggested = next((item["id"] for item in results if item["fits"]), None)
        return Response(
            {
                "invoice": str(row.pk),
                "locked": hidden,
                "outstanding_minor": None if hidden or not open_ else outstanding,
                "suggested": suggested,
                "results": results,
            }
        )


class InvoiceRecipientsView(_View):
    """PR F9: the client's contacts that have an email address, each masked (``a•••@•••``), for the Send dialog."""

    def get(self, request, pk):
        return Response({"results": delivery.recipients(request.user, pk)})


class InvoiceSendView(_View):
    """PR F9: ``POST {contact, credit_note?}`` emails the issued invoice (or that credit note of it) to the contact.
    ``finance.manage`` is checked first (403, audited), before the body is read; the step-up is ``finance.send``. The
    answer (201) is the send's record: ``outcome`` ``sent``, or ``failed`` with a plain ``message`` when the mail
    server refused it or could not be reached. No version: a send changes nothing on the invoice."""

    def post(self, request, pk):
        delivery.may_send(request.user, request=request._request)
        data = _valid(SendSerializer, request)
        row = delivery.send(
            request.user,
            pk,
            contact_id=data["contact"],
            credit_note_id=data.get("credit_note"),
            request=request._request,
        )
        return Response(delivery.send_data(row), status=status.HTTP_201_CREATED)


class ProposalDismissView(APIView):
    """PR F6: ``POST {reason, version}``. The Owner check comes first (403, audited), before the body is read or the
    proposal looked up. The answer is the dismissal: when the proposal may come back."""

    permission_classes = [IsAuthenticated]

    def post(self, request, pk):
        overdue.may_dismiss(request.user, request=request._request)
        data = _valid(DismissProposalSerializer, request)
        try:
            row = overdue.dismiss(
                request.user, pk, reason=data.get("reason"), version=data.get("version"), request=request._request
            )
        except StaleVersion as exc:
            # guard: unscoped-ok: the alert named in the URL; the caller passed the Owner check above
            current = Alert.objects.filter(pk=pk, kind=overdue.PROPOSAL_KIND).values_list("version", flat=True).first()
            if current is not None:
                exc.extra = {"version": current}
            raise
        return Response(
            {
                "id": str(row.pk),
                "alert": str(row.alert_id),
                "invoice": str(row.invoice_id),
                "dismissed_on": row.dismissed_on.isoformat(),
                "returns_on": overdue.returns_on(row.dismissed_on).isoformat(),
            }
        )
