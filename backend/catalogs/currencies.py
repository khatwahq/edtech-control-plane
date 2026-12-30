"""The ISO 4217 codes the ``currencies`` list accepts: the one place that says so.

Money is stored in minor units, and an entry must have exactly two decimals. Finance, expenses and the panel's money
format know that a dinar has three and a yen none (``finance.services.exponent``), but other code still writes two for
every currency: a server's cost (``fleet.Server.cost_amount``), its text on the status pages, and the orders of the
client activity file (``exports.datasets``). Until they all follow the currency, a form must not offer such a code.

``catalogs`` may not import ``finance`` (import-linter), so tests/catalogs/test_currencies.py compares these sets with
finance's. Left out, so unknown here: withdrawn codes, funds and units of account (CLF, XDR), metals and test codes.
"""

from __future__ import annotations

TWO_DECIMALS = frozenset({
    "AED", "AFN", "ALL", "AMD", "AOA", "ARS", "AUD", "AWG", "AZN", "BAM", "BBD", "BDT", "BMD", "BND", "BOB",
    "BRL", "BSD", "BTN", "BWP", "BYN", "BZD", "CAD", "CDF", "CHF", "CNY", "COP", "CRC", "CUP", "CVE", "CZK",
    "DKK", "DOP", "DZD", "EGP", "ERN", "ETB", "EUR", "FJD", "FKP", "GBP", "GEL", "GHS", "GIP", "GMD", "GTQ",
    "GYD", "HKD", "HNL", "HTG", "HUF", "IDR", "ILS", "INR", "IRR", "JMD", "KES", "KGS", "KHR", "KPW", "KYD",
    "KZT", "LAK", "LBP", "LKR", "LRD", "LSL", "MAD", "MDL", "MGA", "MKD", "MMK", "MNT", "MOP", "MRU", "MUR",
    "MVR", "MWK", "MXN", "MYR", "MZN", "NAD", "NGN", "NIO", "NOK", "NPR", "NZD", "PAB", "PEN", "PGK", "PHP",
    "PKR", "PLN", "QAR", "RON", "RSD", "RUB", "SAR", "SBD", "SCR", "SDG", "SEK", "SGD", "SHP", "SLE", "SOS",
    "SRD", "SSP", "STN", "SVC", "SYP", "SZL", "THB", "TJS", "TMT", "TOP", "TRY", "TTD", "TWD", "TZS", "UAH",
    "USD", "UYU", "UZS", "VED", "VES", "WST", "XCD", "XCG", "YER", "ZAR", "ZMW", "ZWG",
})  # fmt: skip
# Three decimals, then none: real currencies, refused with their own error code.
OTHER_DECIMALS = frozenset({
    "BHD", "IQD", "JOD", "KWD", "LYD", "OMR", "TND", "BIF", "CLP", "DJF", "GNF", "ISK", "JPY", "KMF", "KRW",
    "PYG", "RWF", "UGX", "VND", "VUV", "XAF", "XOF", "XPF",
})  # fmt: skip
