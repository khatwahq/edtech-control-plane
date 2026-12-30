"""In which currencies the expenses hold money rows (``core.currencies``): their amounts need each month's rate. The
partners' records are private to ``partners`` and in no report, so no rate is needed for them and nobody asks here."""

from __future__ import annotations

from .models import Expense


def held() -> set[str]:
    # guard: unscoped-ok: ISO codes alone, for the exchange rates and the currencies list's exception
    return set(Expense.objects.order_by().values_list("currency", flat=True).distinct())
