"""In which currencies the expenses hold money rows (``core.currencies``): their amounts need each month's rate. The
partners' records are private to ``partners`` and in no report, so no rate is needed for them and nobody asks here."""

from __future__ import annotations

from .models import Expense


def holds(code: str) -> bool:
    # guard: unscoped-ok: a yes or no about one ISO code, for the currencies list's exception
    return Expense.objects.filter(currency=code).exists()
