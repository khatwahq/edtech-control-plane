"""The one place an app asks whether money a person records may use a currency.

The answer is the currencies list in Settings, Catalogs, and ``catalogs`` gives it: it hands over its read-only
``offered`` when Django starts (``catalogs.apps``). ``catalogs`` imports ``fleet``, so ``fleet``, ``finance``,
``expenses`` and ``crm`` ask here and never import it (import-linter).

**Asked** by the service, inside the write's transaction, for a currency a person chose. **Not asked** for a row that
keeps the currency it has (an edit, a renewal, a reversal, a credit note), for money already owed or in the books in
it (a payment of a client that deals in it, the next bill of a vendor already billed in it, a loan's repayment, the
next month's rate), for what the panel computes,
nor for what a client's server reports: hiding a currency never blocks those, and never a read, a filter or an export.

**In the books.** An app that keeps money rows says so when Django starts (``held_by``), and ``in_the_books`` asks them
all: ``finance`` enters the rates and cannot import ``expenses``.

**A currency hidden at the same moment.** The list is read without a lock, as committed when the question is asked. A
hide committed before that is respected; a write that asked first is kept, even if it commits after the hide.
"""

from __future__ import annotations

from collections.abc import Callable

from rest_framework import exceptions, status

TOTALS = "EGP"  # what the panel converts every total to: a rate has to name it, so it is never hidden
CODE = "currency_not_listed"
MESSAGE = "Choose a currency from the list in Settings, Catalogs."

_offered: Callable[[str], bool] | None = None
_books: list[Callable[[str], bool]] = []


class CurrencyNotListed(exceptions.APIException):
    status_code = status.HTTP_400_BAD_REQUEST
    code = default_code = CODE
    default_detail = MESSAGE

    def __init__(self, field: str):
        super().__init__()
        nested: object = [MESSAGE]
        for name in reversed(field.split(".")):
            nested = {name: nested}
        self.fields = nested  # core.exceptions names it in the answer


def answered_by(offered: Callable[[str], bool]) -> None:
    global _offered
    _offered = offered


def held_by(holds: Callable[[str], bool]) -> None:
    """``holds``: whether a money row of the calling app is in this currency."""
    if holds not in _books:
        _books.append(holds)


def in_the_books(currency: str) -> bool:
    """Whether money somebody recorded is in this currency: its amounts need each month's rate, hidden or not."""
    return any(holds(currency) for holds in _books)


def require_listed(currency: str | None, field: str, *, kept: str | None = None) -> None:
    """400 ``currency_not_listed`` unless ``currency`` is on the list and not hidden. ``field``: the request's name for
    it, dotted when nested (``first_version.currency``). ``kept``: the currency the row already has, always allowed.
    No currency given is the caller's own question."""
    if not currency or currency == kept:
        return
    if _offered is None:
        raise RuntimeError("No app answers for the currencies list (catalogs is not installed).")
    if not _offered(currency):
        raise CurrencyNotListed(field)
