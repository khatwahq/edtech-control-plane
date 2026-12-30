"""finance's permissions, discovered by rbac at startup (rbac/catalog.py). design/finance.md §7.1: they replace catalog
v0's planned ``contracts.*``, ``subscriptions.*`` and ``payments.*`` rows, which were never registered. Scope ``all``
only: a client has no account-manager field yet. Owners hold them through the system role; no other role gets them
at install (FQ8 is the owner's).

- ``finance.view``: read a client's contracts, their versions and commission terms (F1); the monthly reports' marks
  and the report keys, and the finance alerts (report missing, report conflict), which only its holders and Owners
  receive (F2); every server's cost history and cost per month (F3, as ``servers.costs`` does for the servers its
  holder sees); a client's payments, refunds and reversals, with their amounts and receipts (F4); the finance
  Settings, invoices and credit notes (F5a). Never a client's sales: a report's totals and mismatch days,
  a commission line's base and amount and the invoice totals that reveal it also need
  ``clients.business_metrics`` (decision 33).
- ``finance.manage`` (**dangerous**: the 24 h grant wait, Owner notices, a fresh step-up for every write): contracts,
  contract versions and their commission terms (F1); the finance Settings, invoice drafts, adjustments, issue, void
  and credit notes (F5a); with ``finance.view``, resolve a conflicting monthly report (FQ12); the monthly exchange
  rates (F8).
- ``finance.record_payment``: record a client's payment or refund, or reverse one, with a fresh step-up for every write
  (F4), and add or withdraw a receipt of one; it also reads the payments and their receipts back.
- ``finance.revenue``: the revenue dashboard (F8): per client and month, issued invoices minus credit notes. Only with
  ``clients.business_metrics`` as well (revenue per client is a business number, decision 33); the servers' cost and
  the margin also need ``servers.costs``, else the answer carries no cost or margin field at all (§6.2).
"""

PERMISSIONS = [
    {
        "key": "finance.view",
        "label": (
            "See a client's contract, plan, commission terms, invoices and payments, the finance settings, and what "
            "servers cost (never its sales figures)"
        ),
    },
    {
        "key": "finance.manage",
        "label": (
            "Record a client's contracts and commission terms, change the finance settings, build, issue, void "
            "or credit invoices, resolve a conflicting monthly report, and enter the monthly exchange rates"
        ),
        "dangerous": True,
    },
    {
        "key": "finance.record_payment",
        "label": "Record a payment received from a client, or a refund, or reverse one",
    },
    {
        "key": "finance.revenue",
        "label": "See the revenue dashboard (also needs clients.business_metrics; cost and margin need servers.costs)",
    },
    {
        "key": "sales.view",
        "label": (
            "See a client's signed sales events as the platform sent them (read only; amounts also need "
            "clients.business_metrics). Held by no role at install"
        ),
    },
]
