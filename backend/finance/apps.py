from django.apps import AppConfig


class FinanceConfig(AppConfig):
    """Finance (design/finance.md), PR F1: a client's contracts, their append-only versions and the commission terms
    stored on a version, with **no default rate** anywhere. No invoice, payment, report, server cost or dashboard yet
    (PRs F2 to F8), and no screen.

    ``finance`` reads ``fleet`` (the client) and writes only its own tables, plus the client's two contract dates,
    which it mirrors through ``fleet.services``. It never imports ``features`` or anything that suspends a client
    (design/finance.md §5; an import-linter contract)."""

    name = "finance"
