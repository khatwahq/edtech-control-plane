from django.apps import AppConfig


class ExpensesConfig(AppConfig):
    """What the company spends (owner, 24 Dec): the vendor register, editable categories and the
    append-only expense ledger. A record of what was
    paid, entered by hand: no gateway, no billing API, and never a card or account number, only a label.

    The partners' contributions, loans and shares live here too, in tables no report or export reads
    (``partners``, docs/design/partners.md).

    Reads ``fleet`` (the client) and ``finance.services`` helpers; it reaches no server and no network."""

    name = "expenses"

    def ready(self) -> None:
        from core import currencies

        from . import books

        currencies.held_by(books.holds)
