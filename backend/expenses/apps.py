from django.apps import AppConfig


class ExpensesConfig(AppConfig):
    """What the company spends (owner, 24 Dec): the vendor register and its editable categories. A record of what was
    paid, entered by hand: no gateway, no billing API, and never a card or account number, only a label.

    Reads ``fleet`` (the client) and ``finance.services`` helpers; it reaches no server and no network."""

    name = "expenses"
