# Profit and loss

`GET /api/finance/profit-and-loss/` (app `expenses`, which may read `finance`; never the reverse). Read-only. It fills the
owner's board: money received from clients, the company's expenses, and each service's own profit.

## The rules

- **Cash basis.** Revenue is money received: payments minus refunds, on the Cairo day received (`received_on`). An
  invoice, a service charge or a **Khatwa AI plan fee that is not paid is not revenue here**; it counts when its payment
  is recorded. The revenue dashboard (design/finance.md §6) counts issued invoices, so the two differ on purpose.
- **Expenses** are the ledger's, on the day spent. They are the only source of cost: a server's monthly cost
  (`ServerCostMonth`) is the same money seen by server and is not added.
- **Reversed rows** and their reversals are both left out, on both sides: a mistake disappears from the month it was made
  in, and does not become a minus in the month it was found.
- **A service's revenue** is the payments that say it (design/finance.md §1.8). Payments that say none are
  `untagged_revenue_minor`: shown apart, never put into LMS silently, and gone once each payment is tagged.
- **Shared costs** (`shared_expenses_minor`) are the part of the expenses no service owns: a company-wide expense, and an
  allocation line that names only a client. A client can use several services, so counting its line in one would be a
  guess; the expense report's `by_client` still shows it. Shared costs are not spread over the services.
- **Every total equals the sum of its parts:** revenue = the services' + untagged; expenses = the services' + shared;
  profit = the services' + untagged − shared; the totals = the sum of the months (while `series_truncated` is false).
- **Partner contributions and loans** (partners.md) are neither revenue nor an expense and appear nowhere. Profit is
  not distributed.

## Reading it right

`figures_from` says what the figures are, so that a screen can label them: money received and recorded expenses. The
revenue dashboard shows invoices issued, a different number. `notes`, for the whole period and for each month of
`converted`, lists what makes the figures easy to misread:

- `no_expenses_recorded`, with its `service`: the service has revenue above zero and no expense at all in that period or
  month. Its profit looks higher than it is until its costs are entered in the ledger. Nothing is read from the Khatwa AI
  pages: only the ledger counts here;
- `untagged_revenue`: some revenue names no service, so the services' figures are not the whole.

Notes look at every currency: an expense that only lacks an exchange rate is still a recorded one.

## The period

`period=` as everywhere (`core/periods.py`: `7d`, `30d`, `this_month`, `last_month`, `this_year`, `custom` with `from` and
`to`, `lifetime`). That list has no "last 6 months", so the default, without `period`, is the board's: the current month and the
five before it, answered as `custom` with its two days. "Last year" is a `custom` range too.

A month is `complete` when it has ended and lies wholly inside the period: false for the running month. The series keeps
the newest 120 months; the totals are of the whole period.

## Currencies

Currencies are never added: `totals` and `by_month` have one block per currency. `converted` stands beside them in EGP:

- an expense is converted by the rate stored on it, and so is a payment or a refund that has its own rate (`fx_rate`,
  design/finance.md §1.3). One without is converted by the **newest `FxRate` to EGP of the month it was received in**
  (never a rate the other way round, or of another month). `basis` says this, and `revenue_rows.rows_with_own_rate` how
  many of `rows_converted` used their own rate (EGP rows use none);
- each row is rounded once, half up, to the minor unit. An expense's services share its one rounded amount, so they add
  up to it exactly;
- a row with neither rate is **left out, never guessed**: counted in `rows_without_rate`, listed per month and currency,
  and its month and the total say `rates_missing`. The EGP profit is then not the whole profit;
- entering a newer rate for a month changes that month's EGP revenue from payments without their own rate; a payment
  with one, and an expense, never move.

## Who

`finance.revenue` **and** `clients.business_metrics` **and** (`finance.expenses.view` or `finance.expenses.manage`), checked
before the query is read. Without any of them 403, and nothing partial: profit with one side gives the other. The answer
holds totals only: no client, payment, vendor or note. Reading is not audited, as the other reports.

## The answer

```
{
  "period": {"name", "from", "to"},
  "figures_from": {"revenue": "money_received", "expenses": "recorded_expenses"},
  "notes": [{"code": "no_expenses_recorded", "service": "khatwa_ai"}, {"code": "untagged_revenue"}],
  "months": ["2026-07", …],               oldest first
  "series_truncated": false,
  "services": ["lms", "khatwa_ai", "vstream"],
  "totals": [{"currency", "exponent", …figures}],
  "by_month": [{"month", "complete", "currencies": [{"currency", "exponent", …figures}]}],
  "converted": {
    "currency": "EGP", "exponent": 2,
    "basis": {"revenue": "own_rate_else_newest_of_the_month", "expenses": "stored_rate_on_payment_day"},
    "total": {"rates_missing", …figures},
    "by_month": [{"month", "complete", "rates_missing", "notes", …figures}],
    "revenue_rows": {"rows_converted", "rows_without_rate",
                     "totals_without_rate": [{"month", "rows", "currency", "amount_minor", "exponent"}],
                     "rows_with_own_rate"},
    "expense_rows": {the same, without rows_with_own_rate}
  }
}
figures:
  "revenue_minor", "expenses_minor", "profit_minor",
  "margin_bps",                            null when revenue is 0 or less; negative for a loss
  "services": {"lms": {"revenue_minor", "expenses_minor", "profit_minor"}, "khatwa_ai": {…}, "vstream": {…}},
  "untagged_revenue_minor", "shared_expenses_minor"
```

`shared_expenses_minor` is a positive cost (the board shows it with a minus sign). A currency with nothing in a month is not
listed in that month; `converted.by_month` has every month, with zeros.
