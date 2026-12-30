"""In which currencies finance holds money rows (``core.currencies``): one yes or no each, for the exception of the
currencies list. A currency hidden later still has to be paid, and to have its months' rates."""

from __future__ import annotations

from django.db.models import Q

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


def holds(code: str) -> bool:
    """Whether a rate, a money row of any client or a server's cost is in it."""
    # guard: unscoped-ok: a yes or no about one ISO code, for the currencies list's exception
    if FxRate.objects.filter(Q(from_currency=code) | Q(to_currency=code)).exists():
        return True
    # guard: unscoped-ok: the same question about the servers' costs
    if Server.objects.filter(cost_currency=code).exists():
        return True
    # guard: unscoped-ok: the same question about what they cost before, whose months may not be worked out yet
    if ServerCostChange.objects.filter(currency=code).exists():
        return True
    # guard: unscoped-ok: the same question about every kind of money row
    return any(model.objects.filter(currency=code).exists() for model in (*_OF_A_CLIENT, ServerCostMonth))
