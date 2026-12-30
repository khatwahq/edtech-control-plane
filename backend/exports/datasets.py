"""The datasets that can be exported: their columns (listed here, nothing else is written), filters, permissions and
rows. Every row comes from ``for_user`` with the read permission of the matching page, and what that page hides is
empty here too. Free text a person typed (notes, references, reasons, a vendor's purpose) and join links are no
column, but for what the CRM's own lists show (``leads``, ``crm_activity``)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal

from django.utils import timezone
from rest_framework import serializers

from core.periods import PERIODS, parse_period
from crm.models import PROSPECT_READERS
from crm.services import activity_as_listed, leads_as_listed
from expenses.models import LABEL_MAX, Expense, ExpenseAllocation, Service, Vendor
from expenses.models import READERS as EXPENSE_READERS
from expenses.models import VIEW as EXPENSES_VIEW
from expenses.services import filter_expenses, profit_and_loss
from finance.models import PAYMENT_FX_CURRENCY, REVENUE, SALES_LINES, CreditNote, Invoice, InvoiceLine, Payment
from finance.services import (
    as_they_are_settled,
    as_they_count,
    cairo_today,
    contracts_as_listed,
    exponent,
    in_egp,
    revenue_share_of,
)
from fleet.models import Client, ClientContact
from monitoring.models import ACTIVITY_FIELDS, BusinessDay

from .exceptions import Invalid, TooManyRows

MAX_ROWS = 10_000
BUSINESS = "clients.business_metrics"  # a client's sales figures (decision 33 (3))
MASK = "\u2022"


class _Filters(serializers.Serializer):
    """Codes and ids only, so that they can be audited as they are; an unknown filter is refused, never ignored (the
    caller would get more rows than asked for)."""

    def validate(self, attrs):
        unknown = set(self.initial_data) - set(self.fields)
        if unknown:
            raise serializers.ValidationError("Unknown filter.")
        return attrs


class FinanceFilters(_Filters):
    client = serializers.UUIDField(required=False)
    period = serializers.RegexField(r"^(19|20)\d{2}-(0[1-9]|1[0-2])\Z", required=False)


class ContractFilters(_Filters):
    client = serializers.UUIDField(required=False)
    status = serializers.ChoiceField(choices=("active", "awaiting_first_payment", "draft", "ended"), required=False)


class MonthFilters(_Filters):
    """``period``: the month, up to the current one (the default)."""

    period = serializers.RegexField(r"^(19|20)\d{2}-(0[1-9]|1[0-2])\Z", required=False)

    def validate_period(self, value: str) -> str:
        if value > f"{cairo_today():%Y-%m}":
            raise serializers.ValidationError("A month up to the current one.")
        return value


class PeriodFilters(_Filters):
    """The period of the profit and loss page; its own default when none is given."""

    period = serializers.ChoiceField(choices=PERIODS, required=False)
    to = serializers.DateField(required=False)

    def get_fields(self):
        return {**super().get_fields(), "from": serializers.DateField(required=False)}  # a Python keyword

    def validate(self, attrs):
        attrs = super().validate(attrs)
        parse_period({name: str(value) for name, value in attrs.items()})
        return attrs


class ClientFilters(_Filters):
    client = serializers.UUIDField(required=False)
    status = serializers.ChoiceField(choices=Client.Status.values, required=False)
    stage = serializers.ChoiceField(choices=Client.Stage.values, required=False)
    kind = serializers.ChoiceField(choices=Client.Kind.values, required=False)
    include_archived = serializers.BooleanField(required=False)


class ExpenseFilters(_Filters):
    """The filters of the expenses page (``GET /api/finance/expenses/``), with the same meaning."""

    period = serializers.ChoiceField(choices=PERIODS, required=False)
    to = serializers.DateField(required=False)
    vendor = serializers.UUIDField(required=False)
    category = serializers.UUIDField(required=False)
    client = serializers.UUIDField(required=False)
    service = serializers.ChoiceField(choices=Service.values, required=False)
    recurring = serializers.BooleanField(required=False)
    paid_from = serializers.CharField(required=False, allow_blank=True, max_length=LABEL_MAX)

    def get_fields(self):
        return {**super().get_fields(), "from": serializers.DateField(required=False)}  # a Python keyword

    def validate(self, attrs):
        attrs = super().validate(attrs)
        given = {name: str(attrs[name]) for name in ("period", "from", "to") if name in attrs}
        parse_period(given)  # refuses what the page refuses
        return attrs


class ActivityFilters(_Filters):
    """The period of the activity pages; without one the last 30 days."""

    client = serializers.UUIDField(required=False)
    period = serializers.ChoiceField(choices=PERIODS, required=False)
    to = serializers.DateField(required=False)

    def get_fields(self):
        return {**super().get_fields(), "from": serializers.DateField(required=False)}  # a Python keyword

    def validate(self, attrs):
        attrs = super().validate(attrs)
        if "period" not in attrs and "from" not in attrs and "to" not in attrs:
            attrs["period"] = "30d"  # said here, so that the audit event names it
        parse_period({name: str(attrs[name]) for name in ("period", "from", "to") if name in attrs})
        return attrs


class _ListQuery(_Filters):
    """The query of a CRM list by the same names, without its paging. Only the type is checked here: the list itself
    decides which values it takes. The words of a search are a person's own text, so the audit names these filters and
    holds none of their values.

    An empty filter is no filter there, so it is none here; but for ``refused_empty``, which the list refuses empty.
    Spaces are kept, for the list to read them its own way."""

    refused_empty: tuple[str, ...] = ()

    def to_internal_value(self, data):
        if isinstance(data, dict):  # ``validate`` still sees every name that was sent
            data = {name: value for name, value in data.items() if value != "" or name in self.refused_empty}
        return super().to_internal_value(data)

    def get_fields(self):
        fields = super().get_fields()
        for field in fields.values():
            if isinstance(field, serializers.CharField):
                field.trim_whitespace = False
        return fields


class LeadFilters(_ListQuery):
    """The leads list, ``GET /api/crm/prospects/``."""

    refused_empty = ("sort",)

    search = serializers.CharField(required=False)
    stage = serializers.CharField(required=False)
    include_closed = serializers.BooleanField(required=False)
    next = serializers.CharField(required=False)
    never_contacted = serializers.BooleanField(required=False)
    assignee = serializers.CharField(required=False)
    source = serializers.CharField(required=False)
    subject = serializers.CharField(required=False)
    lost_reason = serializers.CharField(required=False)
    priority = serializers.CharField(required=False)
    created_from = serializers.DateField(required=False)
    created_to = serializers.DateField(required=False)
    activity_from = serializers.DateField(required=False)
    activity_to = serializers.DateField(required=False)
    sort = serializers.CharField(required=False)


class CrmActivityFilters(_ListQuery):
    """The feed of every action on every lead, ``GET /api/crm/activity/``."""

    refused_empty = ("period", "from", "to")

    seller = serializers.CharField(required=False)
    kind = serializers.CharField(required=False)
    outcome = serializers.CharField(required=False)
    stage = serializers.CharField(required=False)
    period = serializers.CharField(required=False)
    to = serializers.CharField(required=False)

    def get_fields(self):
        # a Python keyword
        return {**super().get_fields(), "from": serializers.CharField(required=False, trim_whitespace=False)}


class NoFilters(_Filters):
    pass


@dataclass(frozen=True)
class Dataset:
    key: str
    permission: str
    readers: tuple[str, ...]  # one of these is needed too: the read permissions of the matching page
    filters: type[_Filters]
    columns: tuple[str, ...]
    rows: Callable[[object, dict, dict], list[dict]]  # (user, permissions held, filters)
    also: tuple[str, ...] = ()  # every one of these is needed as well, as on the page
    filter_names_only: bool = False  # the audit says which filters were given, never their values


def _capped(queryset, taken: int = 0) -> list:
    """The rows, or a refusal when the file would pass ``MAX_ROWS``: a file is never cut short."""
    found = list(queryset[: MAX_ROWS - taken + 1])
    if len(found) > MAX_ROWS - taken:
        raise TooManyRows(f"More than {MAX_ROWS} rows. Narrow the filters.", "too_many_rows")
    return found


# --- finance ----------------------------------------------------------------------------------------------------------


def _money(minor: int, currency: str) -> Decimal:
    return Decimal(minor).scaleb(-exponent(currency))


def _invoiced(invoice: Invoice) -> int:
    """1 for an invoice that counts as invoiced (issued or overdue), 0 for a draft or a void one."""
    return 1 if invoice.status in (Invoice.Status.ISSUED, Invoice.Status.OVERDUE) else 0


def _settled(invoice: Invoice, *, hide: bool) -> dict:
    if hide or invoice.settlement is None:
        return {}
    return {
        "paid_amount": _money(invoice.paid_sum, invoice.currency),
        "open_amount": _money(invoice.open_sum, invoice.currency),
    }


def _received(payment: Payment) -> int:
    """1 for money in, -1 for money out; a reversal has the other sign of the row it cancels."""
    if payment.kind == Payment.Kind.REVERSAL:
        return -_received(payment.reverses)
    return -1 if payment.kind == Payment.Kind.REFUND else 1


def _worth(payment: Payment) -> dict:
    worth = in_egp(payment)
    return {
        "fx_rate": payment.fx_rate.normalize() if payment.fx_rate is not None else None,
        "amount_egp": None if worth is None else _money(worth, PAYMENT_FX_CURRENCY),
    }


def _client(client) -> dict:
    return {"client_id": str(client.pk), "client_slug": client.slug, "client_name": client.name}


INVOICED, RECEIVED = "invoiced", "received"


def _finance_rows(user, held: dict, filters: dict, parts=(INVOICED, RECEIVED)) -> list[dict]:
    """Invoices, then credit notes (``INVOICED``), then payments, refunds and reversals (``RECEIVED``). ``period`` is
    an invoice's month, and the month a credit note was issued or a payment received. One row per currency, never added
    up. An invoice with a commission line, and its credit notes, show no amount (in no column) without
    ``clients.business_metrics``, as on the invoice pages. A payment's ``purpose`` and ``service`` are the ones that
    count now, later corrections included.

    ``amount`` is as stored: a credit note's, a refund's and a reversal's is positive too, and ``record_type`` gives the
    direction. The two net columns are signed, and each can be added up whole, per currency:

    - ``net_cash``, on **payments, refunds and reversals** (empty on the others): the net cash. A payment is above zero
      and a refund below; a reversal has the other sign of the row it cancels, so a cancelled payment (below zero) or
      refund (above) comes to nothing. A reversal is dated the day it was recorded: with ``period``, the row it cancels
      can be in another file;
    - ``net_invoiced``, on **invoices and credit notes** (empty on the others): the net invoiced, the revenue
      dashboard's figure (``finance.revenue``). An issued or overdue invoice is above zero and a credit note below. A
      draft or a void invoice is zero, because nothing is invoiced by it, and a void invoice's credit notes are zero
      with it. The dashboard goes by the day of issue: to match it, filter the ``date`` column, not ``period`` (an
      invoice's own month).

    They are two columns because an invoice and the payment that settles it are the same money.

    ``settlement``, ``paid_amount`` and ``open_amount`` are an issued invoice's (``finance.settlement``), empty for any
    other row; the two amounts are hidden with the invoice's own.

    ``fx_rate`` and ``amount_egp`` are a payment's, a refund's or a reversal's (``finance.payment_fx``): the rate stored
    on it, and ``amount`` in EGP by it, positive like ``amount``. Both are empty for a foreign row without a rate;
    an EGP row has no rate and is its own ``amount_egp``."""
    view = "finance.view"
    invoices = as_they_are_settled(Invoice.objects.for_user(user, view)).select_related("client")
    invoices = invoices.order_by("period", "client_id", "id")
    notes = CreditNote.objects.for_user(user, view).select_related("invoice__client").order_by("issued_on", "number")
    payments = (
        as_they_count(Payment.objects.for_user(user, view))
        .select_related("client", "reverses")
        .order_by("received_on", "recorded_at", "id")
    )
    if client := filters.get("client"):
        invoices = invoices.filter(client_id=client)
        notes = notes.filter(invoice__client_id=client)
        payments = payments.filter(client_id=client)
    if period := filters.get("period"):
        year, month = (int(part) for part in period.split("-"))
        invoices = invoices.filter(period__year=year, period__month=month)
        notes = notes.filter(issued_on__year=year, issued_on__month=month)
        payments = payments.filter(received_on__year=year, received_on__month=month)
    invoices = _capped(invoices) if INVOICED in parts else []
    notes = _capped(notes, len(invoices)) if INVOICED in parts else []
    payments = _capped(payments, len(invoices) + len(notes)) if RECEIVED in parts else []

    hidden: set = set()  # the invoices whose totals reveal a client's sales
    if BUSINESS not in held:
        ids = [row.pk for row in invoices] + [note.invoice_id for note in notes]
        hidden = set(
            InvoiceLine.objects.for_user(user, view)
            .filter(invoice_id__in=ids, kind__in=SALES_LINES)
            .values_list("invoice_id", flat=True)
        )

    def row(record_type, pk, client, currency, amount_minor, net: dict[str, int], *, hide=False, **extra) -> dict:
        return {
            "record_type": record_type,
            "id": str(pk),
            **_client(client),
            "currency": currency,
            "amount": None if hide else _money(amount_minor, currency),
            **{column: None if hide else _money(sign * amount_minor, currency) for column, sign in net.items()},
            "amount_hidden": hide,
            **extra,
        }

    rows = [
        row(
            "invoice",
            item.pk,
            item.client,
            item.currency,
            item.total_minor,
            {"net_invoiced": _invoiced(item)},
            hide=item.pk in hidden,
            number=item.number,
            status=item.status,
            period=f"{item.period:%Y-%m}",
            date=item.issued_on,
            due_on=item.due_on,
            settlement=item.settlement,
            **_settled(item, hide=item.pk in hidden),
        )
        for item in invoices
    ]
    rows += [
        row(
            "credit_note",
            note.pk,
            note.invoice.client,
            note.currency,
            note.amount_minor,
            {"net_invoiced": -_invoiced(note.invoice)},
            hide=note.invoice_id in hidden,
            number=note.number,
            period=f"{note.invoice.period:%Y-%m}",
            date=note.issued_on,
            related_id=str(note.invoice_id),
        )
        for note in notes
    ]
    rows += [
        row(
            item.kind,
            item.pk,
            item.client,
            item.currency,
            item.amount_minor,
            {"net_cash": _received(item)},
            method=item.method,
            purpose=item.purpose_now or None,
            service=item.service or None,
            date=item.received_on,
            related_id=str(item.reverses_id) if item.reverses_id else None,
            **_worth(item),
        )
        for item in payments
    ]
    return rows


def _invoice_rows(user, held: dict, filters: dict) -> list[dict]:
    return _finance_rows(user, held, filters, parts=(INVOICED,))


def _payment_rows(user, held: dict, filters: dict) -> list[dict]:
    return _finance_rows(user, held, filters, parts=(RECEIVED,))


def _contract_rows(user, held: dict, filters: dict) -> list[dict]:
    """One row per contract with the status, plan and value the Contracts tab shows (``finance.contract_list``)."""
    found = contracts_as_listed(user, filters.get("status", ""), filters.get("client"), MAX_ROWS + 1)
    if len(found) > MAX_ROWS:
        raise TooManyRows(f"More than {MAX_ROWS} rows. Narrow the filters.", "too_many_rows")
    rows = []
    for contract, shown in found:
        now = shown["current"] or {}
        value = now.get("value_minor")
        rows.append(
            {
                "id": str(contract.pk),
                **_client(contract.client),
                "number": contract.number,
                "status": shown["status"],
                "plan": now.get("plan"),
                "value_kind": now.get("value_kind"),
                "currency": now.get("value_currency") or now.get("currency"),
                "amount": None if value is None else _money(value, now["value_currency"]),
                "starts_on": now.get("starts_on"),
                "signed_on": now.get("signed_on"),
                "ends_on": now.get("ends_on"),
            }
        )
    return rows


def _share_rows(user, held: dict, filters: dict) -> list[dict]:
    """The Revenue tab of a month: our share of each client's sales. ``source`` says whether the share is an issued
    invoice's or our estimate; ``incomplete`` that something of it is not known. The sales are the ones in the share's
    own currency, never added up over currencies."""
    year, month = (int(part) for part in filters.get("period", f"{cairo_today():%Y-%m}").split("-"))
    rows = []
    for item in revenue_share_of(user, date(year, month, 1))["results"]:
        share = item["share"]
        currency = share["currency"] or (item["sales"][0]["currency"] if len(item["sales"]) == 1 else None)
        sales = next((line for line in item["sales"] if line["currency"] == currency), None)
        client = item["client"]
        rows.append(
            {
                "client_id": str(client["id"]),
                "client_slug": client["slug"],
                "client_name": client["name"],
                "period": f"{year}-{month:02d}",
                "currency": currency,
                "sales_paid": _money(sales["paid_minor"], currency) if sales else None,
                "sales_reversed": _money(sales["reversed_minor"], currency) if sales else None,
                "reconciliation": item["reconciliation"],
                "rate_percent": None if share["rate_bp"] is None else Decimal(share["rate_bp"]) / 100,
                "share_amount": None if share["amount_minor"] is None else _money(share["amount_minor"], currency),
                "share_source": share["source"],
                "incomplete": share["incomplete"],
                "invoice_number": share["invoice"]["number"] if share["invoice"] else None,
            }
        )
    return rows


def _profit_rows(user, held: dict, filters: dict) -> list[dict]:
    """The profit and loss page's table: one row per month, in EGP, with no total row, so that a column can be added
    up. ``rates_missing``: money without an exchange rate is left out of that month."""
    given = {name: str(value) for name, value in filters.items()}
    found = profit_and_loss(user, given)["converted"]
    currency = found["currency"]
    return [
        {
            "period": row["month"],
            "complete": row["complete"],
            "currency": currency,
            "revenue": _money(row["revenue_minor"], currency),
            "expenses": _money(row["expenses_minor"], currency),
            "profit": _money(row["profit_minor"], currency),
            "margin_percent": None if row["margin_bps"] is None else Decimal(row["margin_bps"]) / 100,
            **{f"profit_{name}": _money(row["services"][name]["profit_minor"], currency) for name in Service.values},
            "untagged_revenue": _money(row["untagged_revenue_minor"], currency),
            "shared_expenses": _money(row["shared_expenses_minor"], currency),
            "rates_missing": row["rates_missing"],
        }
        for row in found["by_month"]
    ]


# --- clients ----------------------------------------------------------------------------------------------------------


def mask_email(value: str) -> str:
    """The first character and the shape only, as the panel masks a contact: ``a•••@•••``."""
    return value[0] + MASK * 3 + "@" + MASK * 3 if value else ""


def mask_phone(value: str) -> str:
    """The last two digits only."""
    if not value:
        return ""
    digits = "".join(char for char in value if char.isdigit())
    return f"{MASK * 4} {digits[-2:]}" if len(digits) > 4 else MASK * 4


def _client_rows(user, held: dict, filters: dict) -> list[dict]:
    """One row per contact, and one for a client without contacts. Archived clients only when asked for, as on the
    clients page."""
    reader = next(key for key in CLIENTS.readers if key in held)
    clients = Client.objects.for_user(user, reader).order_by("name", "id")
    if client := filters.get("client"):
        clients = clients.filter(pk=client)
    for name in ("status", "stage", "kind"):
        if value := filters.get(name):
            clients = clients.filter(**{name: value})
    if not filters.get("status") and not filters.get("include_archived"):
        clients = clients.exclude(status=Client.Status.ARCHIVED)
    clients = _capped(clients)
    contacts: dict = {}
    for contact in _capped(
        ClientContact.objects.for_user(user, reader)
        .filter(client_id__in=[item.pk for item in clients])
        .order_by("name", "id")
    ):
        contacts.setdefault(contact.client_id, []).append(contact)

    rows: list[dict] = []
    for item in clients:
        base = {
            **_client(item),
            "kind": item.kind,
            "stage": item.stage,
            "status": item.status,
            "domain": item.domain,
            "support_policy": item.support_policy,
            "support_until": item.support_until,
            "contract_start": item.contract_start,
            "contract_end": item.contract_end,
        }
        for contact in contacts.get(item.pk) or [None]:
            row = dict(base)
            if contact is not None:
                row.update(
                    contact_name=contact.name,
                    contact_role=contact.role_label,
                    contact_email_masked=mask_email(contact.email),
                    contact_phone_masked=mask_phone(contact.phone),
                )
            rows.append(row)
            if len(rows) > MAX_ROWS:
                raise TooManyRows(f"More than {MAX_ROWS} rows. Narrow the filters.", "too_many_rows")
    return rows


# --- expenses ---------------------------------------------------------------------------------------------------------


def _expenses(user, filters: dict):
    """The rows the expenses page lists for these filters."""
    given = {name: str(filters[name]) for name in ("period", "from", "to") if name in filters}
    names = ("vendor", "category", "client", "service", "recurring", "paid_from")
    return filter_expenses(
        Expense.objects.for_user(user, EXPENSES_VIEW),
        period=parse_period(given),
        **{name: filters[name] for name in names if name in filters},
    )


def _net(minor: int, expense: Expense) -> Decimal:
    """The column to add up in a spreadsheet: a reversal's is below zero, so a cancelled expense comes to nothing."""
    return _money(-minor if expense.kind == Expense.Kind.REVERSAL else minor, expense.currency)


def _expense_rows(user, held: dict, filters: dict) -> list[dict]:
    """One row per expense and one per reversal, each amount once. ``amount`` is as stored: a reversal's is positive
    too, and ``kind`` gives the direction; ``net_amount`` is the one to add up. The exchange rate is the one entered;
    nothing is converted or added up. Which clients and services a row belongs to is the ``expense_allocations``
    dataset."""
    found = _capped(
        _expenses(user, filters)
        .select_related("vendor", "category", "reversed_by")
        .order_by("-spent_on", "-recorded_at", "id")
    )
    rows = []
    for item in found:
        undone = getattr(item, "reversed_by", None)  # no such row: an AttributeError
        rows.append(
            {
                "id": str(item.pk),
                "number": item.number,
                "kind": item.kind,
                "reverses_id": str(item.reverses_id) if item.reverses_id else None,
                "reversed_by_id": str(undone.pk) if undone else None,
                "spent_on": item.spent_on,
                "vendor_id": str(item.vendor_id),
                "vendor_name": item.vendor.name,
                "category_id": str(item.category_id),
                "category_name": item.category.name,
                "currency": item.currency,
                "amount": _money(item.amount_minor, item.currency),
                "net_amount": _net(item.amount_minor, item),
                "fx_rate": item.fx_rate.normalize() if item.fx_rate is not None else None,
                "fx_currency": item.fx_currency,
                "paid_from": item.paid_from,
                "cycle": item.cycle,
                "allocation_count": item.allocation_count,
                "recorded_at": timezone.localtime(item.recorded_at).isoformat(timespec="seconds"),
            }
        )
    return rows


def _allocation_rows(user, held: dict, filters: dict) -> list[dict]:
    """One row per allocation line of the expenses that ``expenses`` holds for the same filters: **every** line of such
    an expense, so that they add up to its amount. The column is ``allocated_amount`` and the expense's own amount is
    not repeated. A company-wide expense has no line, so no row here."""
    lines = _capped(
        ExpenseAllocation.objects.for_user(user, EXPENSES_VIEW)
        .filter(expense__in=_expenses(user, filters).order_by().values("pk"))
        .select_related("expense", "client")
        .order_by("-expense__spent_on", "-expense__recorded_at", "expense_id", "created_at", "id")
    )
    return [
        {
            "expense_id": str(line.expense_id),
            "expense_number": line.expense.number,
            "expense_kind": line.expense.kind,
            "spent_on": line.expense.spent_on,
            **(_client(line.client) if line.client_id else {}),
            "service": line.service,
            "currency": line.expense.currency,
            "allocated_amount": _money(line.amount_minor, line.expense.currency),
            "net_allocated_amount": _net(line.amount_minor, line.expense),
        }
        for line in lines
    ]


def _vendor_rows(user, held: dict, filters: dict) -> list[dict]:
    """The whole register, vendors that are switched off included (``active`` says which)."""
    found = _capped(Vendor.objects.for_user(user, EXPENSES_VIEW).select_related("category").order_by("name", "id"))
    return [
        {
            "id": str(item.pk),
            "name": item.name,
            "active": item.active,
            "category_id": str(item.category_id) if item.category_id else None,
            "category_name": item.category.name if item.category_id else None,
            "currency": item.currency,
            "paid_from": item.paid_from,
            "service": item.service,
        }
        for item in found
    ]


# --- activity ---------------------------------------------------------------------------------------------------------


def _activity_rows(user, held: dict, filters: dict) -> list[dict]:
    """One row per client and day, as the client's activity page shows it: counts only, empty where nothing was
    measured. Our own internal clients are in it, with their ``client_kind``. The orders of a day are one text
    (``EGP 3 897.00; USD 1 20.00``: currency, count, amount; ``?`` for one not measured), because a day may have several
    currencies; courses and gateways are not in it."""
    period = parse_period({name: str(filters[name]) for name in ("period", "from", "to") if name in filters})
    days = BusinessDay.objects.for_user(user, BUSINESS).filter(day__lte=period.last)
    if period.first is not None:
        days = days.filter(day__gte=period.first)
    if "client" in filters:
        days = days.filter(client=filters["client"])
    found = _capped(days.select_related("client").order_by("day", "client__name", "client_id"))
    return [
        {
            "day": row.day,
            **_client(row.client),
            "client_kind": row.client.kind,
            **{name: getattr(row, name) for name in ACTIVITY_FIELDS},
            "orders": "; ".join(
                f"{o['currency']} {'?' if o['count'] is None else o['count']} "
                f"{'?' if o['amount'] is None else format(o['amount'], '.2f')}"
                for o in sorted(row.orders or [], key=lambda order: order["currency"])
            )
            if row.orders is not None
            else "?",
        }
        for row in found
    ]


# --- leads ------------------------------------------------------------------------------------------------------------


def _moment(value) -> str | None:
    """A time as the panel's day has it (Cairo), to the second."""
    if not value:
        return None
    moment = value if isinstance(value, datetime) else datetime.fromisoformat(value)
    return timezone.localtime(moment).isoformat(timespec="seconds")


def _as_listed(rows_of: Callable, user, filters: dict) -> list[dict]:
    """The rows a CRM list makes for the same query (``rows_of``), with its refusals as an export's own."""
    query = {name: str(value).lower() if isinstance(value, bool) else str(value) for name, value in filters.items()}
    try:
        found = rows_of(user, query, MAX_ROWS)
    except serializers.ValidationError:
        raise Invalid("Some filters are unknown or invalid.", "invalid_filters") from None
    if found is None:
        raise TooManyRows(f"More than {MAX_ROWS} rows. Narrow the filters.", "too_many_rows")
    return found


def _lead_rows(user, held: dict, filters: dict) -> list[dict]:
    """The rows of the leads list for the same query, in its order, under the caller's own CRM scope. The list makes
    them (``crm.services.leads_as_listed``), so what it masks is masked here for everybody, whoever may reveal it: the
    phone, and any phone or email in the last action's line. In a file so is one typed into the name, the brand, the
    subject or the next step's title."""
    rows = []
    for lead in _as_listed(leads_as_listed, user, filters):
        package, step, last = (lead[name] or {} for name in ("package", "next_follow_up", "last_action"))
        currency, minor = lead["estimate_currency"], lead["estimate_minor"]
        rows.append(
            {
                "id": lead["id"],
                "name": lead["name"],
                "brand_name": lead["brand_name"],
                "subject": lead["subject"],
                "phone_masked": lead["phone_masked"],
                "has_whatsapp": lead["has_whatsapp"],
                **{f"{field}_slug": lead[field] for field in ("stage", "source", "lost_reason")},
                **{f"{field}_name": lead[f"{field}_name"] for field in ("stage", "source", "lost_reason")},
                "priority": lead["priority"],
                "assignee_id": lead["assignee"],
                "assignee_name": lead["assignee_name"],
                "estimate_currency": currency,
                "estimate_amount": None if minor is None else _money(minor, currency),
                "package_id": package.get("id"),
                "package_name": package.get("name"),
                "next_step_kind": step.get("kind"),
                "next_step_title": step.get("title"),
                "next_step_due_on": date.fromisoformat(step["due_on"]) if step else None,
                "next_step_due_time": _clock(step.get("due_time")),
                "next_step_status": step.get("status"),
                "never_contacted": lead["never_contacted"],
                "last_action_kind": last.get("kind"),
                "last_action_outcome": last.get("outcome"),
                "last_action_by": last.get("by_name"),
                "last_action_at": _moment(last.get("at")),
                "last_action_text": last.get("text"),
                "last_activity_at": _moment(lead["last_activity_at"]),
                "created_at": _moment(lead["created_at"]),
                "updated_at": _moment(lead["updated_at"]),
            }
        )
    return rows


def _crm_activity_rows(user, held: dict, filters: dict) -> list[dict]:
    """The rows of the feed of every action for the same query, newest first, under the caller's own CRM scope
    (``crm.services.activity_as_listed``). A phone or email typed into the action's text, the lead's name or its brand
    is hidden for everybody."""
    rows = []
    for action in _as_listed(activity_as_listed, user, filters):
        lead, stages = action["prospect"], action["stage_names"]
        rows.append(
            {
                "id": action["id"],
                "occurred_at": _moment(action["occurred_at"]),
                "author_id": action["author"],
                "author_name": action["author_name"],
                "lead_id": lead["id"],
                "lead_name": lead["name"],
                "lead_brand_name": lead["brand_name"],
                "lead_stage_slug": lead["stage"],
                "lead_stage_name": stages["lead"],
                "action_kind": action["kind"],
                "action_outcome": action["outcome"],
                "duration_minutes": action["duration_minutes"],
                "action_text": action["body"],
                "from_stage_slug": action["from_stage"],
                "from_stage_name": stages["from"],
                "to_stage_slug": action["to_stage"],
                "to_stage_name": stages["to"],
            }
        )
    return rows


def _clock(value: str | None) -> str | None:
    return f"{time.fromisoformat(value):%H:%M}" if value else None


FINANCE = Dataset(
    key="finance",
    permission="finance.export",
    readers=("finance.view",),  # finance.manage alone does not read payments
    filters=FinanceFilters,
    columns=(
        "record_type",
        "id",
        "client_id",
        "client_slug",
        "client_name",
        "number",
        "status",
        "method",
        "purpose",
        "service",
        "period",
        "date",
        "due_on",
        "currency",
        "amount",
        "net_invoiced",
        "net_cash",
        "amount_hidden",
        "related_id",
        "settlement",
        "paid_amount",
        "open_amount",
        "fx_rate",
        "amount_egp",
    ),
    rows=_finance_rows,
)

CLIENTS = Dataset(
    key="clients",
    permission="clients.export",
    readers=("clients.view", "clients.manage"),
    filters=ClientFilters,
    columns=(
        "client_id",
        "client_slug",
        "client_name",
        "kind",
        "stage",
        "status",
        "domain",
        "support_policy",
        "support_until",
        "contract_start",
        "contract_end",
        "contact_name",
        "contact_role",
        "contact_email_masked",
        "contact_phone_masked",
    ),
    rows=_client_rows,
)

EXPENSES = Dataset(
    key="expenses",
    permission="finance.export",
    readers=(EXPENSES_VIEW,),
    filters=ExpenseFilters,
    columns=(
        "id",
        "number",
        "kind",
        "reverses_id",
        "reversed_by_id",
        "spent_on",
        "vendor_id",
        "vendor_name",
        "category_id",
        "category_name",
        "currency",
        "amount",
        "net_amount",
        "fx_rate",
        "fx_currency",
        "paid_from",
        "cycle",
        "allocation_count",
        "recorded_at",
    ),
    rows=_expense_rows,
)

EXPENSE_ALLOCATIONS = Dataset(
    key="expense_allocations",
    permission="finance.export",
    readers=(EXPENSES_VIEW,),
    filters=ExpenseFilters,
    columns=(
        "expense_id",
        "expense_number",
        "expense_kind",
        "spent_on",
        "client_id",
        "client_slug",
        "client_name",
        "service",
        "currency",
        "allocated_amount",
        "net_allocated_amount",
    ),
    rows=_allocation_rows,
)

VENDORS = Dataset(
    key="vendors",
    permission="finance.export",
    readers=(EXPENSES_VIEW,),
    filters=NoFilters,
    columns=("id", "name", "active", "category_id", "category_name", "currency", "paid_from", "service"),
    rows=_vendor_rows,
)

CONTRACTS = Dataset(
    key="contracts",
    permission="finance.export",
    readers=("finance.view",),
    filters=ContractFilters,
    columns=(
        "id",
        "client_id",
        "client_slug",
        "client_name",
        "number",
        "status",
        "plan",
        "value_kind",
        "currency",
        "amount",
        "starts_on",
        "signed_on",
        "ends_on",
    ),
    rows=_contract_rows,
)

_ONLY_RECEIVED = {"method", "purpose", "service", "net_cash", "fx_rate", "amount_egp"}
_ONLY_INVOICED = {
    "number", "status", "period", "due_on", "net_invoiced", "amount_hidden", "settlement", "paid_amount", "open_amount",
}  # fmt: skip

INVOICES = Dataset(
    key="invoices",
    permission="finance.export",
    readers=("finance.view",),
    filters=FinanceFilters,
    columns=tuple(name for name in FINANCE.columns if name not in _ONLY_RECEIVED),
    rows=_invoice_rows,
)

PAYMENTS = Dataset(
    key="payments",
    permission="finance.export",
    readers=("finance.view",),
    filters=FinanceFilters,
    columns=tuple(name for name in FINANCE.columns if name not in _ONLY_INVOICED),
    rows=_payment_rows,
)

REVENUE_SHARE = Dataset(
    key="revenue_share",
    permission="finance.export",
    readers=("finance.view",),
    also=("sales.view", BUSINESS),
    filters=MonthFilters,
    columns=(
        "client_id",
        "client_slug",
        "client_name",
        "period",
        "currency",
        "sales_paid",
        "sales_reversed",
        "reconciliation",
        "rate_percent",
        "share_amount",
        "share_source",
        "incomplete",
        "invoice_number",
    ),
    rows=_share_rows,
)

PROFIT_AND_LOSS = Dataset(
    key="profit_and_loss",
    permission="finance.export",
    readers=EXPENSE_READERS,
    also=(REVENUE, BUSINESS),
    filters=PeriodFilters,
    columns=(
        "period",
        "complete",
        "currency",
        "revenue",
        "expenses",
        "profit",
        "margin_percent",
        *(f"profit_{name}" for name in Service.values),
        "untagged_revenue",
        "shared_expenses",
        "rates_missing",
    ),
    rows=_profit_rows,
)

ACTIVITY = Dataset(
    key="activity",
    permission="activity.export",
    readers=(BUSINESS,),
    filters=ActivityFilters,
    columns=("day", "client_id", "client_slug", "client_name", "client_kind", *ACTIVITY_FIELDS, "orders"),
    rows=_activity_rows,
)

LEADS = Dataset(
    key="leads",
    permission="crm.export",
    readers=PROSPECT_READERS,
    filters=LeadFilters,
    columns=(
        "id",
        "name",
        "brand_name",
        "subject",
        "phone_masked",
        "has_whatsapp",
        "stage_slug",
        "stage_name",
        "source_slug",
        "source_name",
        "lost_reason_slug",
        "lost_reason_name",
        "priority",
        "assignee_id",
        "assignee_name",
        "estimate_currency",
        "estimate_amount",
        "package_id",
        "package_name",
        "next_step_kind",
        "next_step_title",
        "next_step_due_on",
        "next_step_due_time",
        "next_step_status",
        "never_contacted",
        "last_action_kind",
        "last_action_outcome",
        "last_action_by",
        "last_action_at",
        "last_action_text",
        "last_activity_at",
        "created_at",
        "updated_at",
    ),
    rows=_lead_rows,
    filter_names_only=True,
)

CRM_ACTIVITY = Dataset(
    key="crm_activity",
    permission="crm.export",
    readers=PROSPECT_READERS,
    filters=CrmActivityFilters,
    columns=(
        "id",
        "occurred_at",
        "author_id",
        "author_name",
        "lead_id",
        "lead_name",
        "lead_brand_name",
        "lead_stage_slug",
        "lead_stage_name",
        "action_kind",
        "action_outcome",
        "duration_minutes",
        "action_text",
        "from_stage_slug",
        "from_stage_name",
        "to_stage_slug",
        "to_stage_name",
    ),
    rows=_crm_activity_rows,
    filter_names_only=True,
)

DATASETS = {
    dataset.key: dataset
    for dataset in (
        FINANCE, CLIENTS, EXPENSES, EXPENSE_ALLOCATIONS, VENDORS, CONTRACTS, INVOICES, PAYMENTS, REVENUE_SHARE,
        PROFIT_AND_LOSS, ACTIVITY, LEADS, CRM_ACTIVITY,
    )
}  # fmt: skip
