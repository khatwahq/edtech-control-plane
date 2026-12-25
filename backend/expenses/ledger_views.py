"""The expense ledger and its report (``/api/finance/``).

| Route | GET | POST |
| --- | --- | --- |
| ``expenses/`` | the ledger, newest day first | an expense |
| ``expenses/<id>/`` | one row | |
| ``expenses/<id>/reverse/`` | | its reversal, once |
| ``expense-report/`` | totals by month, category, vendor, client and service | |
| ``profit-and-loss/`` | money received against expenses, per month and service (``expenses.profit_loss``) | |

``period=`` (``core.periods``): the list's default is everything, the report's is this month. Both also filter by
``vendor``, ``category``, ``client``, ``service``, ``recurring`` and ``paid_from`` (the exact label), and the list
pages with ``offset``. People are named by their panel name, read at each request and stored nowhere, beside
their id, never an email. ``converted`` is the amount in EGP (``reports.in_egp``), or null. Reading needs
``finance.expenses.view`` or ``manage``; writing ``manage`` and a fresh step-up. Each expense lists its receipts
(``receipt_views``)."""

from __future__ import annotations

import uuid

from django.db.models import Prefetch
from rest_framework import status
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from core.periods import Period, parse_period
from finance.services import exponent

from . import ledger, profit_loss, reports
from .models import LABEL_MAX, Expense, ExpenseAllocation, ExpenseReceipt, Service
from .receipt_views import RECEIPT_PEOPLE, receipt_data
from .serializers import ExpenseInput, ReverseInput
from .services import filter_expenses
from .views import ExpensesView, category_data, reader

PAGE = 200


def _readable(user):
    key = reader(user)
    return (
        Expense.objects.for_user(user, key)
        .select_related("vendor", "category", "recorded_by", "reverses", "reversed_by__recorded_by")
        .prefetch_related(
            Prefetch(
                "allocations",
                queryset=ExpenseAllocation.objects.for_user(user, key).select_related("client"),
                to_attr="scoped_lines",
            ),
            Prefetch(
                "receipts",  # never their bytes
                queryset=ExpenseReceipt.objects.for_user(user, key).select_related(*RECEIPT_PEOPLE).defer("content"),
                to_attr="scoped_receipts",
            ),
        )
    )


def _reversal(row: Expense) -> dict:
    """The reversal of this expense, its number, when, and who reversed it; all null when nobody did."""
    try:
        undone = row.reversed_by
    except Expense.DoesNotExist:
        undone = None
    return {
        "reversed_by": str(undone.pk) if undone else None,
        "reversed_by_number": undone.number if undone else None,
        "reversed_at": undone.recorded_at if undone else None,
        "reversed_by_staff": str(undone.recorded_by_id) if undone else None,
        "reversed_by_staff_name": undone.recorded_by.name if undone else None,
    }


def expense_data(row: Expense) -> dict:
    lines = [
        {
            "client": (
                {"id": str(line.client_id), "name": line.client.name, "slug": line.client.slug}
                if line.client_id
                else None
            ),
            "service": line.service or None,
            "amount_minor": line.amount_minor,
        }
        for line in row.scoped_lines
    ]
    return {
        "id": str(row.pk),
        "number": row.number,
        "kind": row.kind,
        "spent_on": row.spent_on,
        "vendor": {"id": str(row.vendor_id), "name": row.vendor.name},
        "category": category_data(row.category),
        "amount_minor": row.amount_minor,
        "currency": row.currency,
        "exponent": exponent(row.currency),
        "converted": reports.egp_data(row),
        "fx_rate": format(row.fx_rate.normalize(), "f") if row.fx_rate is not None else None,
        "fx_currency": row.fx_currency or None,
        "paid_from": row.paid_from,
        "recurring": bool(row.cycle),
        "cycle": row.cycle or None,
        "note": row.note,
        "company_wide": not lines,
        "allocations": lines,
        "reverses": str(row.reverses_id) if row.reverses_id else None,
        "reverses_number": row.reverses.number if row.reverses_id else None,
        **_reversal(row),
        "reason": row.reason,
        "receipts": [receipt_data(receipt) for receipt in row.scoped_receipts],
        "recorded_by": str(row.recorded_by_id),
        "recorded_by_name": row.recorded_by.name,
        "recorded_at": row.recorded_at,
    }


def _one(user, pk, code=status.HTTP_200_OK) -> Response:
    row = _readable(user).filter(pk=pk).first()
    if row is None:
        raise NotFound
    return Response(expense_data(row), status=code)


def query_id(params, name: str) -> uuid.UUID | None:
    if name not in params:
        return None
    try:
        return uuid.UUID(params[name])
    except ValueError:
        raise ValidationError({name: ["Give an id."]}) from None


def _filters(params) -> dict:
    service = params.get("service", "")
    if service and service not in Service.values:
        raise ValidationError({"service": [f"One of {', '.join(Service.values)}."]})
    recurring = params.get("recurring")
    if recurring and recurring not in ("true", "false"):
        raise ValidationError({"recurring": ["true or false."]})
    label = params.get("paid_from", "").strip()
    if len(label) > LABEL_MAX or "\0" in label:
        raise ValidationError({"paid_from": ["Give the label of a card or account."]})
    return {
        **{name: query_id(params, name) for name in ("vendor", "category", "client")},
        "service": service,
        "recurring": recurring == "true" if recurring else None,
        "paid_from": label,
        "period": parse_period(params),
    }


def query_offset(params) -> int:
    value = params.get("offset", "0")
    if not (value.isascii() and value.isdigit() and len(value) <= 9):
        raise ValidationError({"offset": ["A whole number."]})
    return int(value)


def within(rows, field: str, period: Period | None):
    if period is None:
        return rows
    if period.first is not None:
        rows = rows.filter(**{f"{field}__gte": period.first})
    return rows.filter(**{f"{field}__lte": period.last})


class LedgerView(ExpensesView):
    def get(self, request):
        params = request.query_params
        rows = filter_expenses(_readable(request.user), **_filters(params))
        offset = query_offset(params)
        found = list(rows.order_by("-spent_on", "-recorded_at", "id")[offset : offset + PAGE + 1])
        return Response({"results": [expense_data(row) for row in found[:PAGE]], "more": len(found) > PAGE})

    def post(self, request):
        ledger.may_record(request.user, request=request._request)
        serializer = ExpenseInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = dict(serializer.validated_data)
        data["currency_code"] = data.pop("currency")
        data["paid_from_label"] = data.pop("paid_from", "")
        row = ledger.record(request.user, request=request._request, **data)
        return _one(request.user, row.pk, status.HTTP_201_CREATED)


class ExpenseView(ExpensesView):
    def get(self, request, pk):
        return _one(request.user, pk)


class ExpenseReverseView(ExpensesView):
    def post(self, request, pk):
        ledger.may_reverse(request.user, request=request._request)
        serializer = ReverseInput(data=request.data)
        serializer.is_valid(raise_exception=True)
        reason = serializer.validated_data["reason"]
        row = ledger.reverse(request.user, pk, reason=reason, request=request._request)
        return _one(request.user, row.pk, status.HTTP_201_CREATED)


class ExpenseReportView(ExpensesView):
    def get(self, request):
        filters = _filters(request.query_params)
        period = filters.pop("period") or parse_period({"period": "this_month"})
        return Response(reports.report(request.user, reader(request.user), period, **filters))


class ProfitAndLossView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        key = profit_loss.may_read(request.user)  # refused before the query is read
        period = parse_period(request.query_params, profit_loss.cairo_today()) or profit_loss.default_period()
        return Response(profit_loss.report(request.user, key, period))
