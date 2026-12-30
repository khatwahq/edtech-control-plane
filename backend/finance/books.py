"""In which currencies finance holds money rows (``core.currencies``): codes alone, for the exception of the
currencies list. A currency hidden later still has to be paid, and to have its months' rates."""

from __future__ import annotations

from fleet.models import Client, Server, ServerCostChange

from .models import Adjustment, ContractVersion, FxRate, Invoice, Payment, ServerCostMonth, ServiceCharge

_OF_A_CLIENT = {
    ContractVersion: "contract__client",
    Invoice: "client",
    Payment: "client",
    Adjustment: "client",
    ServiceCharge: "client",
}


def deals_in(client: Client, code: str) -> bool:
    """Whether a contract, an invoice, a payment, an adjustment or a service charge of this client is in it."""
    return any(
        # guard: unscoped-ok: one fact about the client whose payment is recorded, for the currencies list's exception
        model.objects.filter(**{of_client: client}, currency=code).exists()
        for model, of_client in _OF_A_CLIENT.items()
    )


def currencies_of(client: Client) -> list[str]:
    """Every currency this client deals in, by code: what its payment form offers beside the Settings list."""
    found: set[str] = set()
    for model, of_client in _OF_A_CLIENT.items():
        # guard: unscoped-ok: the currency codes of one client, for a reader of every client's finance (scope all)
        rows = model.objects.filter(**{of_client: client}).order_by()
        found.update(rows.values_list("currency", flat=True).distinct())
    return sorted(found)


def held() -> set[str]:
    """Every currency a rate, a money row of any client or a server's cost is in."""
    # guard: unscoped-ok: ISO codes alone, for the exchange rates and the currencies list's exception
    rates = FxRate.objects.order_by().values_list("from_currency", "to_currency").distinct()
    found = {code for pair in rates for code in pair}
    # guard: unscoped-ok: the same of the servers' costs
    found.update(Server.objects.order_by().values_list("cost_currency", flat=True).distinct())
    # what the servers cost before too: those months may not be worked out yet
    for model in (*_OF_A_CLIENT, ServerCostMonth, ServerCostChange):
        # guard: unscoped-ok: the same of every kind of money row
        found.update(model.objects.order_by().values_list("currency", flat=True).distinct())
    return found - {"", None}
