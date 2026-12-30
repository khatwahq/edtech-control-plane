"""Settings and invoices API, PR F5a (design/finance.md §1.2, §4, §7, §11). No screen uses it yet (F5b, F7).

| Route | GET | POST / PATCH |
| --- | --- | --- |
| ``/api/finance/settings/`` | the finance Settings | PATCH: change them (step-up ``finance.settings``) |
| ``/api/finance/invoices/`` | invoices (``?client=&period=YYYY-MM&status=&settlement=``) | build a month's draft |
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
(design/finance.md §7.1, decision 33 (3)); without it the answer says ``"commission": "hidden"``. The paid, open and
overpaid amounts and the allocations are hidden with the total they would reveal (a payment's amount is read without
that permission); the word ``settlement`` stays: it is no amount, and whoever chases a late invoice needs it.
``?status=overdue`` lists what is still to pay: an invoice paid late keeps that status (§1.9). Every write needs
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

from . import (
    allocations,
    commission,
    corrections,
    delivery,
    finance_settings,
    invoices,
    order_credits,
    overdue,
    settlement,
)
from .exceptions import StaleVersion
from .models import (
    READERS,
    SALES_LINES,
    CreditNote,
    FinanceSettings,
    Invoice,
    InvoiceLine,
    InvoiceSend,
    PaymentAllocation,
    Service,
)
from .serializers import (
    AdjustSerializer,
    BuildDraftSerializer,
    CreditSerializer,
    DismissProposalSerializer,
    InvoiceVersionSerializer,
    IssueSerializer,
    SendSerializer,
    SettingsInput,
    VoidSerializer,
)
from .server_costs import cairo_today, exponent, parse_month
from .views import COMMISSION_NUMBERS, _is_uuid

BUSINESS = "clients.business_metrics"
PAGE = 200
NOTE_TEXT = {**commission.REASONS, **order_credits.NOTES}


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
        "invoice_footer": row.invoice_footer or None,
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
    hidden = line.kind in SALES_LINES and not sales
    return {
        "position": line.position,
        "kind": line.kind,
        "description": line.description,
        "amount_minor": None if hidden else line.amount_minor,
        "basis": None if hidden else line.basis,
        "adjustment": str(line.adjustment_id) if line.adjustment_id else None,
        "service": line.service,
    }


def _credit_data(note: CreditNote, hide_totals: bool, *, detail: bool = False) -> dict:
    # as issued, from the note's own snapshot; null: not in it
    issued = {"seller_name": invoices.seller_of(note), "footer": invoices.footer_of(note)} if detail else {}
    return {
        "id": str(note.pk),
        "number": note.number,
        "issued_on": note.issued_on,
        # a full credit note equals the invoice's total, which is hidden then (it reveals the commission)
        "amount_minor": None if hide_totals else note.amount_minor,
        "currency": note.currency,
        "reason": note.reason,
        "for_reversed_orders": note.for_reversed_orders,
        "snapshot_sha256": note.snapshot_sha256,
        **issued,
    }


def _invoice_data(row: Invoice, sales: bool, *, detail: bool = False) -> dict:
    lines = row.scoped_lines
    has_commission = any(line.kind in SALES_LINES for line in lines)
    hide_totals = has_commission and not sales
    notes = list(row.commission_notes)
    settled = settlement.read(row)
    no_amounts = hide_totals or settled.word is None  # a draft or a void invoice has no settlement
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
        "settlement": settled.word,
        "paid_minor": None if no_amounts else settled.paid_minor,
        "open_minor": None if no_amounts else settled.open_minor,
        "overpaid_minor": None if no_amounts else settled.overpaid_minor,
        "commission": ("hidden" if hide_totals else "shown") if has_commission else "none",
        "commission_notes": [{"code": code, "text": NOTE_TEXT.get(code, code)} for code in notes],
        "report": (
            {"id": str(row.monthly_report_id), "version": row.monthly_report.version} if row.monthly_report_id else None
        ),
        "newer_data": row.newer_data,
        "edited_at": row.edited_at,
        "built_at": row.built_at,
        "issued_on": row.issued_on,
        "due_on": row.due_on,
        "payment_terms_days": row.payment_terms_days,
        "days_overdue": invoices.days_overdue(row, cairo_today()),
        "snapshot_sha256": row.snapshot_sha256 or None,
        "voided_at": row.voided_at,
        "void_reason": row.void_reason or None,
        "void_reason_code": row.void_reason_code or None,
        "version": row.version,
        "lines": [_line_data(line, sales) for line in lines],
        "credit_notes": [_credit_data(note, hide_totals, detail=detail) for note in row.scoped_credit_notes],
    }
    if detail:
        # the issued content as issued (seller-side and client names, lines, totals): business numbers
        data["snapshot"] = (row.snapshot or None) if sales else None
        data["footer"] = invoices.footer_of(row)  # as issued: the seller's own text, no business number
        data["seller_name"] = invoices.seller_of(row)  # as issued; null: not in the snapshot
        # an invoice that billed orders by the piece: what later reversals gave back, and what is still open
        data["order_credits"] = order_credits.summary(row) if sales else None
    return data


def _readable(user):
    reader = _reader(user)
    return (
        settlement.with_settlement(Invoice.objects.for_user(user, reader))
        .select_related("client", "monthly_report")
        .prefetch_related(
            Prefetch(
                "lines",  # a line's service is its charge's or its adjustment's
                queryset=InvoiceLine.objects.for_user(user, reader).select_related("charge", "adjustment"),
                to_attr="scoped_lines",
            ),
            Prefetch("credit_notes", queryset=CreditNote.objects.for_user(user, reader), to_attr="scoped_credit_notes"),
        )
    )


def _one(user, pk) -> dict:
    row = _readable(user).filter(pk=pk).first()
    if row is None:
        raise NotFound
    data = _invoice_data(row, BUSINESS in rbac.effective_permissions(user), detail=True)
    sends = InvoiceSend.objects.for_user(user, _reader(user)).filter(invoice=row).select_related("sent_by")
    # the payments linked to it, cancelled links and reversed payments included; none named while its total is hidden
    links = allocations.with_parties(PaymentAllocation.objects.for_user(user, _reader(user)).filter(invoice=row))
    hidden = data["commission"] == "hidden"
    data["allocations"] = [] if hidden else [allocations.data(link) for link in links]
    data["allocations_hidden"] = hidden and links.exists()
    correction = corrections.readable(user, _reader(user)).filter(invoice=row).first()
    data["correction"] = (
        corrections.data(correction, BUSINESS in rbac.effective_permissions(user)) if correction is not None else None
    )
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
            if wanted == Invoice.Status.OVERDUE:  # paid late, or credited: its status stays, but nothing is overdue
                rows = rows.filter(open_sum__gt=0)
        if (word := request.query_params.get("settlement")) is not None:
            if word not in settlement.SETTLEMENTS:
                raise ValidationError({"settlement": ["Give a known settlement."]})
            rows = rows.filter(settlement=word)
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
            service=data.get("service", Service.LMS),
            version=data.get("version"),
            request=request._request,
        )


class InvoiceIssueView(_InvoiceWrite):
    gate = staticmethod(invoices.may_issue)
    serializer = IssueSerializer

    def change(self, request, pk, data):
        invoices.issue(
            request.user,
            pk,
            version=data.get("version"),
            confirm_missing_commission=tuple(data.get("confirm_missing_commission") or ()),
            request=request._request,
        )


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
            for_reversed_orders=data.get("for_reversed_orders"),
            version=data.get("version"),
            request=request._request,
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
