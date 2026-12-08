from django.apps import AppConfig


class FinanceConfig(AppConfig):
    """Finance (design/finance.md), PR F1: a client's contracts, their append-only versions and the commission terms
    stored on a version, with **no default rate** anywhere; from PR F3, each server's cost per closed month
    (``ServerCostMonth``, from fleet's cost history) and the empty ``FxRate`` table. No invoice, payment, report or
    dashboard yet (PRs F2 to F8), and no screen.

    ``finance`` reads ``fleet`` (the client) and writes only its own tables, plus the client's two contract dates,
    which it mirrors through ``fleet.services``. It never imports ``features`` or anything that suspends a client
    (design/finance.md §5; an import-linter contract)."""

    name = "finance"
