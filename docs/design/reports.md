# The Reports section

Status: **being built**, page by page (2026-12-27). Boards: Screens 75 to 84. The app is `backend/reports/`: it has no table, one
permission (for the files, §9) and no write. Each page is one request that joins what the other apps answer about a period.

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

## 3. Client health (Screen 77), `GET /api/reports/client-health/`

Needs `clients.business_metrics` and `finance.view`. Everything is **as of the period's last day** (today at the latest), and every change is
over the 30 days before it, whatever the period.

**The score**, out of 100. The weights are the board's; the board does not say what earns full marks, so that is **proposed here**:

| Part | Points | Full marks | None |
| --- | --- | --- | --- |
| Activity: active in 7 days, of all students | 40 | 40% or more | 0% |
| Growth: students active in 30 days, against 30 days before | 25 | +15% or more | a fall of 10% or more (no change: 10 points) |
| Payment: days the oldest unpaid invoice is late | 20 | nothing late | 30 days |
| Features: used in 30 days, of those the platform reports | 15 | all | none |

At risk is below 55, watch from 55, healthy from 75. With the board's own example numbers these rules put every client in the state the board
shows, a few points apart.

- No report in the last 7 days: **no score**, `not_measured`. It is counted apart, never as healthy or at risk.
- It reports but has no student yet (a new platform): no score either, for the reason `no_students`. `measured` counts it, as it did report.
- A part that alone is not known (a new client has no growth yet) is left out and the others are scaled to 100.
- The invoice's **amount** does not change the score, only how late it is: the board names both, and an amount needs a scale nobody gave.
- `reasons` are codes, the most urgent first: `no_report`, `no_students`, `active_fell`, `few_active`, `invoice_late`, `growing`, `steady`. The page writes the
  sentence from them and the row's numbers.
- `by_month`: the same score at each month's end, with what was unpaid **then**. A client is counted from the month it went live, and only its days since then are in any number: one live for less than 30 days has no growth, up or down.

**Where the board shows what is not reported:** 4 of its 9 features (codes, community, parents, certificates) are in no report, so `features`
names them in `not_reported` and the score counts the other 5. The AI column of the board is the minutes **left**, which only the Khatwa AI
service knows; here it is the minutes **used** in 30 days.

## 4. Khatwa AI (Screen 79), `GET /api/reports/khatwa-ai/`

Needs `clients.business_metrics` and what the Money tab of Khatwa AI needs. Two sources stand side by side:

| From | What |
| --- | --- |
| the platforms' daily reports | `minutes`, `attempts` and their change; `students` (30 days, and their share of the active ones at the same clients); `score`; `by_day` (periods up to 92 days); `by_month` |
| the Khatwa AI service and the plans kept here | `money` (the Money tab's own report: revenue, cost by provider, server, profit, margin) and `minutes_left`. In US dollars, never converted. When the service is off or silent: `null` and `why` |
| the usage history kept here | `provider_cost_per_minute`, by the month a client's cycle started in, without the service's server |

- The platforms' numbers are of the clients that count, from the day each went live. `change_bp` compares only the clients that were live
  through both spans (`compared_clients`): one that went live since is not growth. `minutes_left` is of the clients that count today.
- The money is the Money tab's own, of every client. One that is not counted and has money in the period keeps a row in `by_client`,
  with `counted` = `false`, its money and no numbers.
- The two count minutes apart: the platform by the length of a recording until its result is in, the service by what it charged. They can
  differ a little and are never added or mixed.
- The average score is weighted by the recordings of each day.
- `minutes_left` is of the cycle a client is in **today**: a plan's minutes renew every month. So the board's "months left" does not exist;
  `runs_out_on` is the day the minutes end at the cycle's pace so far, `null` when they last until it renews.
- `measured` of `subscribed` clients sent Khatwa AI numbers in the last week.

**Not reported by any platform yet** (`not_reported`): exam scores of students who use it against the others, how the scores are spread,
and how often a student comes back. All three are planned in `edtech-learning/1` (DATA_LAYER.md §13).

## 5. Operations (Screen 81), `GET /api/reports/operations/`

Needs a server read permission, and shows the servers in service that it reaches. `deployments` and `alerts` keep their own permissions; without
them the block is `{"hidden": true}`.

It is about the servers we run, so a trial's and our own servers are in it too: nothing here adds up clients.

| Block | What it is |
| --- | --- |
| `uptime` | the share of the panel's checks in which the site, the dashboard and the API all answered; per server also day by day (periods up to 92 days). `down_minutes` is from the outages: the first failed check to the one that saw it well again. A server that is not checked has `null`, and `measured` of `servers` says how many are |
| `deployments` | runs that have ended. Only one whose version was seen running is a success; a rolled back one is a failure |
| `alerts` | opened in the period, by kind, and how many of them are still open |
| `versions` | what is installed **now**, the newest version offered, and the clients held at a version |
| `disks` | the fullest disk of each server **now**, with the server page's own forecast: when it passes **80%**, not 100% |
| `response` | the platform's mean time to answer, by month, weighted by the reports |
| `recovery` | the mean length of the outages that began in the month and have ended |

The checks' and the metrics' days are UTC days, two or three hours off the Cairo day at its edges. So for the first hours after midnight in
Cairo a period that begins today (one day, or a month on its 1st) has no check yet: `uptime.starts_at` then says when they begin (else `null`), and yesterday's are never shown as today's.
A server with a failed check never reads 100%: its share is at most 99.99%.

## 6. Overview (Screen 75), `GET /api/reports/overview/`

Needs `clients.business_metrics` at scope all. It repeats the figures of the other pages and computes few of its own, so a card and the page
behind it agree. Each block also needs its own page's permission; without it the block is `{"hidden": true}`, and `attention.hidden` names
the kinds that could not be looked at, so that an empty list is not read as "all is well".

| Block | What it is |
| --- | --- |
| `clients` | the clients that count **now** (live customers), how many of them reported today, and how many were live at each month's end |
| `students` | active in 30 and 7 days, all students, and the last 8 weeks. `change` compares only the clients known at **both** ends (`change.clients`): a client that began to report, or went live since, is not growth |
| `money` | from the Money page: collected, expenses, profit, what is owed, by month, by kind and the 5 largest clients with the share of the first 3 |
| `money.recurring` | the support share collected in the last month shown. The Khatwa AI subscriptions stand beside it, in dollars, in `khatwa_ai` |
| `khatwa_ai` | revenue, cost and margin of the period, or `why` they are not known |
| `attention` | **today**, whatever the period: clients losing students, late invoices, clients without a report for 7 days, servers with an open backup alert. `count` is of all, at most 5 are named. The first and the third are of the clients that count; an invoice and a backup are real whoever the client is |
| `week` | the last 7 days as facts: what was collected and from whom, how the active students moved and who moved them most, clients few of whose students are active, and in `sales` the demos booked and the leads won and lost (for a reader of every lead) |

**Where it differs from the board:**

- The panel does not keep the day a client left, so an archived client is in no month of `clients.by_month`.
- A client counts as «ما بعتش تقرير» after 7 days, the rule of the Client health page; the board names one after 4.

## 7. Sales (Screen 80), `GET /api/reports/sales/`

Needs a CRM read permission; with scope `own` it is the report of the reader's own leads, and `scope` says so. Of `crm.view` and `crm.manage` the one with the wider scope decides. The leads are added up in the database, not read one by one. There is no client filter: a
lead is not a client.

Two sets, never mixed. **Came in**: the leads added in the period, followed to where they are now. **Ended**: the leads won or lost in the
period, whenever they came in.

| Block | Set | What it is |
| --- | --- | --- |
| `new`, `new_by_month` | came in | the count, and by month and source |
| `won` | ended | converted in the period |
| `conversion` | came in | won **by now**, of those that came in. The newest leads had the least time, so a short period reads low |
| `open` | now | open leads and what the sellers expect from them, in EGP; another currency stands beside it (`without_rate`): a lead has no rate |
| `funnel` | came in | how many got to each stage or past it, for the stages as they are set up; `of_previous_bp` is the share of the step before |
| `stage_days` | won | average days in each stage; the parts add up to the whole |
| `forecast` | now | the open worth by stage, times the stage's chance |
| `stuck` | now | more than 14 days in the same stage, whatever was logged meanwhile |
| `lost` | lost | by reason, and from which stage |
| `packages`, `subjects` | came in | by package (`null`: not decided) and by subject, the 8 most common |
| `sources` | came in | leads, demos, won, days to win, and what those clients have paid so far (for a reader of the revenue), with the payments that have no exchange rate beside it in `without_rate` |

**The chance of a stage is measured, not set.** The board shows 5, 15, 35 and 60%, and the panel has no place where such a number is entered.
So it is the share that was won among all leads that ever reached the stage and have ended. Under 10 of them there is no chance (`null`), and
then no expected total either.

**What no lead has a field for** (`not_recorded`): the number of students, so no «حجمه قد إيه», and the money spent on a source, so no cost
per lead or per client. Both need a field first.

## 8. CRM activity (Screen 84), `GET /api/reports/crm-activity/`

Needs a CRM read permission. With scope `own` it counts what was done on the reader's own leads, and `scope` says so. The wider permission decides, as on the Sales page. No client filter.

A **contact** is a logged call, WhatsApp, meeting or demo; a note is none. A call **reached** the lead unless it ended in no answer, busy or a
wrong number.

| Block | What it is |
| --- | --- |
| `calls`, `answered` | of the period, against the period before |
| `first_response` | the median time from the lead's coming in to its first contact, for the leads of the period; `not_contacted` counts those still waiting |
| `overdue` | follow-ups late **now**, by the CRM's own rule |
| `by_week` | the newest 8 weeks up to the period's last day, from Saturday; a demo is in `meetings` |
| `by_speed` | the leads of the period by how fast the first contact was, and how many are won by now |
| `call_times` | the share of calls that reached the lead, by weekday (0 is Monday) and two hours. Under 5 calls: `null`, and it cannot be `best` |
| `contacts_to_win` | the leads won in the period, by the contacts logged before that |
| `sellers` | calls, WhatsApp and demos by who logged them; won leads, first contact and late follow-ups by whom they are assigned to. `won_of_demos_bp`: of the leads they showed a demo in the period, those won by now |
| `on_time` | follow-ups due in the month, done before they were late. A moved follow-up counts by its new day only: the panel does not keep the old one |
| `outcomes` | how the calls ended |
| `demos` | leads with a demo planned or logged in the month, and those that had it; a lead counts once a month |

## 9. The library (Screen 82), `/api/reports/library/`

`GET` lists the reports whose page opens for the caller: `report`, `page`, `name` in both languages, `ready`, `can_export` and
`last_exported_at` (the newest download by anybody; a moment, not a person). `learning` stands in the list with `ready` = `false` until its
page has data. `POST` with `report`, `language` (`en`, `ar`) and the page's own `period`, `from`, `to` and `client` answers with an Excel
file.

- **The file is the page's own answer** to the same reader, by the same method, written as sheets: the figures first, with the period before
  and the change, then one sheet for each table that has a row. A test compares the declared fields with real answers, so a figure added to a
  page is in its file, or is left out by name.
- An empty cell is a number that is not known, and the first sheet says so. A block that the reader's role hides is named there, with no
  figure. Amounts are in EGP, those of Khatwa AI in US dollars; money without an exchange rate stands beside, in text, and is never added.
- **Who:** `reports.export` (dangerous, only Owners at install) and what the page needs. Then the step-up `exports.create` and the budget of
  10 exports an hour, as for every export (decision 56). Every attempt is in the audit log as `reports.exported`: the report, the period,
  the client's id, the number of sheets and the file's sha256, never a figure or a name. Nothing is stored.
- No student's name is in any report. A phone number or an email address that somebody typed into a lead's name, brand or subject is hidden.
- **Not built:** PDF (the owner: no, for now), and reports sent by email (after 1 January 2027; the email will hold a link into the panel,
  never a file or a figure).
