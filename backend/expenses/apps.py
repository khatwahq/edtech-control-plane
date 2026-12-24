from django.apps import AppConfig


class ExpensesConfig(AppConfig):
    """What the company spends (owner, 24 Dec): the vendor register, editable categories and the
    append-only expense ledger. A record of what was
    paid, entered by hand: no gateway, no billing API, and never a card or account number, only a label.

    Reads ``fleet`` (the client) and ``finance.services`` helpers; it reaches no server and no network."""

    name = "expenses"
