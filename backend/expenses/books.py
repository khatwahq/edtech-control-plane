"""In which currencies the expenses hold money rows (``core.currencies``): their amounts need each month's rate."""

from __future__ import annotations

from .models import Expense, PartnerEntry


def holds(code: str) -> bool:
    # guard: unscoped-ok: a yes or no about one ISO code, for the currencies list's exception
    spent = Expense.objects.filter(currency=code).exists()
    # guard: unscoped-ok: the same question about the partners' entries
    return spent or PartnerEntry.objects.filter(currency=code).exists()
