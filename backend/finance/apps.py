from django.apps import AppConfig


class FinanceConfig(AppConfig):
    """Finance (design/finance.md). PR F1: a client's contracts, their append-only versions and the commission terms
    stored on a version, with **no default rate** anywhere. PR F2: the signed monthly report (``/hooks/monthly/``, its
    keys, its storage and checks, the missing and conflict alerts). PR F3: each server's cost per closed month
    (``ServerCostMonth``, from fleet's cost history) and the empty ``FxRate`` table. PR F4: payments, refunds and
    reversals recorded by hand (``Payment``, immutable from creation). PR F5a: the finance Settings, the commission
    calculators, invoices (drafts, adjustments, gapless numbers, salted snapshots, void, credit notes, the overdue
    sweep). No dashboard yet (F8), and no screen.

    ``finance`` reads ``fleet`` (the client) and writes only its own tables, plus the client's two contract dates,
    which it mirrors through ``fleet.services``. It never imports ``features`` or anything that suspends a client
    (design/finance.md §5; an import-linter contract)."""

    name = "finance"

    def ready(self) -> None:
        from core import currencies

        from . import books

        currencies.held_by(books.holds)
