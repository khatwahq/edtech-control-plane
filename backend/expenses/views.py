"""The vendor register and the expense categories (``/api/finance/``).

Reading needs ``finance.expenses.view`` or ``finance.expenses.manage``, through ``for_user``. Writing needs
``finance.expenses.manage`` and a fresh step-up (``finance.expenses``); each write view checks the permission first,
before it reads the request or looks anything up. Lists are whole (a register of tens of rows); ``?active=true|false``
filters them. A vendor's ``next_due``, ``cycle_starts``, ``following_due``, ``last_expense`` and ``expected_amount`` are
computed (``billing``).
"""

from __future__ import annotations

from rest_framework import status
from rest_framework.exceptions import NotFound, ValidationError
from rest_framework.permissions import BasePermission, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from finance.services import cairo_today
from rbac import services as rbac

from . import billing, services
from .models import MANAGE, READERS, Expense, ExpenseCategory, Vendor
from .serializers import CategoryInput, VendorInput

LIMIT = 500


class HoldsReader(BasePermission):
    def has_permission(self, request, view):
        if request.method not in ("GET", "HEAD", "OPTIONS"):
            return True  # a write: the view's first call decides, and audits a refusal
        held = rbac.effective_permissions(request.user)
        return any(key in held for key in view.readers)


def reader(user, readers: tuple[str, ...] = READERS) -> str:
    held = rbac.effective_permissions(user)
    return next((key for key in readers if key in held), readers[0])


class ExpensesView(APIView):
    readers = READERS

    def get_permissions(self):
        return [IsAuthenticated(), HoldsReader()]


def category_data(row: ExpenseCategory) -> dict:
    return {
        "id": str(row.pk),
        "slug": row.slug,
        "name": row.name,
        "name_ar": row.name_ar,
        "active": row.active,
        "version": row.version,
    }


def vendor_data(row: Vendor, last: Expense | None, billed_in: list[str], today) -> dict:
    return {
        "id": str(row.pk),
        "name": row.name,
        "purpose": row.purpose,
        "category": category_data(row.category) if row.category_id else None,
        "currency": row.currency or None,
        "billed_in": billed_in,  # its next bill may be in any of these, also when it is hidden in Settings now
        "paid_from": row.paid_from,
        "service": row.service or None,
        "billing": row.billing or None,
        "due_day": row.due_day,
        "due_month": row.due_month,
        "owner": {"id": str(row.owner_id), "name": row.owner.name} if row.owner_id else None,
        **billing.due_data(row, last, today),
        "note": row.note,
        "active": row.active,
        "version": row.version,
    }


def _active_filter(request, rows):
    value = request.query_params.get("active")
    if value is None:
        return rows
    if value not in ("true", "false"):
        raise ValidationError({"active": ["true or false."]})
    return rows.filter(active=value == "true")


def _list(request, rows, data):
    found = list(_active_filter(request, rows).order_by("name", "id")[: LIMIT + 1])
    return Response({"results": [data(row) for row in found[:LIMIT]], "more": len(found) > LIMIT})


def _input(serializer_class, request) -> tuple[dict, int | None]:
    serializer = serializer_class(data=request.data)
    serializer.is_valid(raise_exception=True)
    values = dict(serializer.validated_data)
    return values, values.pop("version", None)


def _vendor_data_for(user, vendors):
    """``vendor_data`` with what it needs of the ledger, read once for all of ``vendors`` (a queryset)."""
    ledger = Expense.objects.for_user(user, reader(user))
    last, billed_in = billing.newest_expenses(ledger, vendors), billing.currencies(ledger, vendors)
    today = cairo_today()
    return lambda row: vendor_data(row, last.get(row.pk), billed_in.get(row.pk, []), today)


def _categories(user):
    return ExpenseCategory.objects.for_user(user, reader(user))


def _vendors(user):
    return Vendor.objects.for_user(user, reader(user)).select_related("category", "owner")


def _one(rows, pk, data, code=status.HTTP_200_OK):
    row = rows.filter(pk=pk).first()
    if row is None:
        raise NotFound
    return Response(data(row), status=code)


def _vendor(user, pk, code=status.HTTP_200_OK):
    rows = _vendors(user).filter(pk=pk)
    return _one(rows, pk, _vendor_data_for(user, rows), code)


class CategoriesView(ExpensesView):
    def get(self, request):
        return _list(request, _categories(request.user), category_data)

    def post(self, request):
        services.may_save_category(request.user, request=request._request)
        values, _ = _input(CategoryInput, request)
        row = services.create_category(request.user, values, request=request._request)
        return _one(_categories(request.user), row.pk, category_data, status.HTTP_201_CREATED)


class CategoryView(ExpensesView):
    def get(self, request, pk):
        return _one(_categories(request.user), pk, category_data)

    def patch(self, request, pk):
        services.may_save_category(request.user, request=request._request)
        values, version = _input(CategoryInput, request)
        services.update_category(request.user, pk, values, version=version, request=request._request)
        return _one(_categories(request.user), pk, category_data)


class VendorsView(ExpensesView):
    def get(self, request):
        rows = _vendors(request.user)
        return _list(request, rows, _vendor_data_for(request.user, rows))

    def post(self, request):
        services.may_save_vendor(request.user, request=request._request)
        values, _ = _input(VendorInput, request)
        row = services.create_vendor(request.user, values, request=request._request)
        return _vendor(request.user, row.pk, status.HTTP_201_CREATED)


class VendorView(ExpensesView):
    def get(self, request, pk):
        return _vendor(request.user, pk)

    def patch(self, request, pk):
        services.may_save_vendor(request.user, request=request._request)
        values, version = _input(VendorInput, request)
        services.update_vendor(request.user, pk, values, version=version, request=request._request)
        return _vendor(request.user, pk)


class VendorsDueView(ExpensesView):
    """The two cards over the vendor list (``billing.summary``)."""

    def get(self, request):
        return Response(billing.summary(request.user, reader(request.user)))


class VendorOwnersView(ExpensesView):
    """Who a vendor can be given to, for the form's picker: id and name only."""

    readers = (MANAGE,)

    def get(self, request):
        rows = services.possible_owners().order_by("name", "id").values_list("id", "name")
        return Response({"results": [{"id": str(pk), "name": name} for pk, name in rows]})
