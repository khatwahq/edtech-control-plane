"""The exchange rate stored on a payment (design/finance.md §1.3): how many EGP one unit of its currency was worth on
the day, as a person entered it. A new payment or refund that is not in EGP needs one (``require``). A row recorded
before that rule, and its reversal, may have none, so the column stays nullable. It is held as an expense holds its own
(``expenses.ledger``: the same type, digits, refusals and rounding; a test compares the two), except that it is always
to EGP, so no second currency is stored.

It informs about its own payment only. No balance, allocation, settlement, share, revenue or profit figure reads it, and
no two currencies are added with it. ``FxRate`` is another thing: the panel's rate of a month."""

from __future__ import annotations

import re
from decimal import ROUND_HALF_UP, Decimal, localcontext

from .exceptions import Invalid
from .models import FX_DIGITS, FX_PLACES, PAYMENT_FX_CURRENCY, Payment
from .server_costs import exponent

_DECIMAL = re.compile(rf"\d{{1,{FX_DIGITS - FX_PLACES}}}(\.\d{{1,{FX_PLACES}}})?", re.ASCII)


def checked(rate, currency: str) -> Decimal | None:
    """The rate as stored; null or empty: none was given."""
    if rate is None or rate == "":
        return None
    if not isinstance(rate, str) or not _DECIMAL.fullmatch(rate) or Decimal(rate) <= 0:
        raise Invalid("Give the exchange rate as a decimal string above zero.", "invalid_fx_rate")
    if currency == PAYMENT_FX_CURRENCY:
        raise Invalid("An exchange rate is between two currencies.", "same_currency")
    return Decimal(rate)


def require(rate: Decimal | None, currency: str) -> None:
    """Of a new payment or refund, never of a reversal, which copies what its row holds."""
    if rate is None and currency != PAYMENT_FX_CURRENCY:
        raise Invalid("Give the exchange rate: what one unit of the currency was worth in EGP.", "fx_rate_required")


def in_egp(row: Payment) -> int | None:
    """The amount in EGP minor units, above zero like the amount itself, rounded once, half up; None without a rate."""
    if row.currency == PAYMENT_FX_CURRENCY:
        return row.amount_minor
    if row.fx_rate is None:
        return None
    with localcontext() as context:
        context.prec = 60  # exact for any amount times any stored rate
        scale = Decimal(10) ** (exponent(PAYMENT_FX_CURRENCY) - exponent(row.currency))
        return int((Decimal(row.amount_minor) * row.fx_rate * scale).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def data(row: Payment) -> dict:
    """The two fields a payment answers with, beside its amount and for the same readers."""
    worth = in_egp(row)
    return {
        "fx_rate": None if row.fx_rate is None else format(row.fx_rate.normalize(), "f"),
        "converted": None
        if worth is None
        else {
            "currency": PAYMENT_FX_CURRENCY,
            "amount_minor": worth,
            "exponent": exponent(PAYMENT_FX_CURRENCY),
        },
    }
