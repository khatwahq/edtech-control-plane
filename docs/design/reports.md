# The Reports section

Status: **being built**, page by page (2026-12-27). Boards: Screens 75 to 84. The app is `backend/reports/`: it has no table, no
permission and no write. Each page is one request that joins what the other apps answer about a period.

## 1. What every report does

| | |
| --- | --- |
| Period | `period` = `7d`, `30d`, `this_month` (default), `last_month`, `this_year`, `custom` with `from` and `to`, `lifetime` |
| Comparison | always, in `compared_with`: this month and this year against the **same days** of the one before, last month against the whole month before it, the others against as many days right before. Lifetime: `null`. The page's switch only shows or hides it |
| Change | `change_bp`, basis points; `null` when there was nothing above zero before |
| Client | `client` = an id. What belongs to the whole company is then `null`, with `why` = `company_wide` |
| Counted | A client counts in the totals only when it is a customer (`kind`), is live (`stage`) and has a go-live day (`went_live_at`), and only from that Cairo day on. Trials, our own clients and the days before go-live stay stored and are in no total, no month, no trend and no comparison. The rule is in one place, `fleet.models.in_totals` and `counted_days` |
| Money | An amount that was invoiced or paid is real and stays in, whoever the client is. A ratio, as the money per student, has the same clients above and below the line |
| One client that is not counted (a trial, our own, an archived one) | Asked for by `client`, the report is of its own numbers, and `client.counted` is `false`. For a counted one `client.counted_from` is the day it went live |
| Not known | `null` and never zero: the page says «مش متقاس». `why` or a count of clients (`measured` of `clients`) says the reason |
| Permission | that of the pages the figures come from. Without it: 403, nothing partial |
| Months | the period's own, and at least the last 6, ending with the period's last month; 24 at most |

A comparison is not an average: a part of a month is never set against a whole one.

## 2. Money (Screen 76), `GET /api/reports/money/`

Needs what the profit and loss needs: `finance.revenue`, `clients.business_metrics` and an expense reader.

Every amount is in **EGP**, by the rules of the profit and loss: an amount in another currency counts by the rate stored on it, a
payment without one by the newest rate of its month, an invoice by the newest rate of the month it was issued in. Without a rate it is not
in the figure but beside it, in `without_rate`, per currency.

| Block | What it is |
| --- | --- |
| `collected`, `invoiced` | the period, the period before, the change. Collected: payments minus refunds by the day received. Invoiced: issued invoices minus credit notes by the day issued |
| `owed` | open on invoices **today**, whatever the period; the late part, by age (0 to 30, 31 to 60, over 60 days after the due date), and the five latest invoices |
| `per_student` | collected over students, both of the clients that count and reported a number in the week that ends with the period (`collected_minor`, `students`): `measured` of `clients` has to stand beside it |
| `by_month` | invoiced and collected |
| `by_kind` | what came in, by what it was for: `upfront`, `revenue_share`, `khatwa_ai`, `vstream`, `other`, `untagged` (nobody said) |
| `days_to_pay` | from the invoice's day to the day of the payment that settled it, for invoices issued in the months shown and fully paid; `unpaid` counts the others |
| `profit` | expenses and profit with their change, both month by month with the running sum, and expenses by category |
| `by_client` | each client's months, total, the cost the ledger allocates to it, its margin and its money per student |
| `forecast` | **`null`** (`no_instalments_recorded`), see below |

**Where the board shows what the panel does not have:**

- **The next 3 months.** The panel records no instalment plan and no expected amount for a revenue share, so there is nothing to add up. It
  needs a decision: a list of expected payments per contract, entered by a person.
- **«تأسيس» (setup fees)** is not a purpose a payment can have. Such a payment is in `other`.
- **A client's margin** is only as good as the ledger: a cost that no expense line gives to the client is not in it, and a client without
  any cost has `null`, not 100%.
