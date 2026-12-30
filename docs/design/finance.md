# Finance (phase "Revenue"): design note (status: accepted with the owner's answers, 2026-12-09)

This note designs the panel's finance work: the client's contract and plan, the signed monthly transactions report
from each platform, Khatwa's commission, invoices, payments, the overdue rule and its link to suspension, and the
revenue dashboard. It adds no code. Every money rule or business definition that is the owner's to make is written
as options with a recommendation, and is collected in §10 (the owner questions, also in the Supervisor's
`QUESTIONS.md` under "For Moataz (morning, 9 Dec): FINANCE"). The parts that do not depend on an answer are marked
**neutral** in §8 and can be built meanwhile.

**The owner's answers (2026-12-09, decisions 41, 42, 44 and 45) are in §11.** Where §11 and an earlier section
differ, §11 wins; the earlier text stays to show the options weighed.

The scope, from the Supervisor (2026-12-08):

- a client page with the contract, plan, servers, releases, a transactions tab, invoices and payments;
- a signed monthly transactions report from each platform, with no student personal data: its schema and its
  verification;
- Khatwa's commission per month, invoice generation, an overdue alert, and a link to suspension as a proposal only;
  the commission definition is the owner's decision, so it is built behind a setting with **no default rate**;
- a revenue dashboard: revenue per client against server cost.

What this note keeps from earlier decisions:

- **Payments are recorded by hand** (decision 5). No gateway, no card data, no outbound call to a bank or a payment
  provider.
- **No export** (decision 22, replaced by decision 56: server-side CSV exists, no screen does): no CSV, no PDF built by the panel, no download, no "copy all", no print used as an
  export. How an invoice reaches the client is therefore an owner question (§4.4, FQ6).
- **No new outbound destination** (decision 18). The monthly report is pushed by the platform to the panel's existing
  `hooks` host, like the agent's report (decision 33): it is inbound. No currency-rate API is called (§6.3).
- **Business numbers stay behind their permission** (decision 33 (4), `clients.business_metrics`), and business roles
  never reach technical functions (decision 21).
- **A suspension is decided by a person** (design/phase-3.md §4, decision 35's PR 3i). Finance only proposes one (§5).
- **The provider is data** (decision 37): server cost is read from the server's record, whoever the provider is.

## 0. What the platform records today (read from the platform repository's `main`, 2026-12-08)

The report's schema (§2) follows the platform's real fields:

| Platform fact | Where | What it means here |
| --- | --- | --- |
| `Order`: `status` `PENDING` / `PAID` / `CANCELLED`, `payment_method`, `total_amount` (decimal, 2 places), `created_at`, `paid_at` | `backend/payments/models.py`, `choices.py` | a sale is a `PAID` order, dated by `paid_at` |
| Payment methods `DUMMY_CARD`, `DUMMY_WALLET`, `INSTAPAY` (labelled "trial"; no gateway) | `payments/choices.py` | the method is a short upper-case code; the list will change, so the schema takes a strict pattern, not a fixed enum |
| A `PAID` order cannot be cancelled; there is **no refund** state | `dashboard_api/views.py` (`cancel`) | refunds do not exist today: the report carries `refunds: null` (not measured) until the platform adds them (FQ3) |
| **One currency per platform**, from `CLIENT_CURRENCY` (default `EGP`); `Order` has no currency column | `project/settings.py`, `core/client_config.py` | every amount of one report is in the platform's one currency today; the schema still allows a list, as the agent's report does |
| `Enrollment.source`: `PURCHASE`, `FREE`, `ADMIN` | `payments/models.py`, `choices.py` | a staff member can grant access without an order (`ADMIN`): relevant to a commission on sales (FQ2) |
| An `online_sales` feature flag (decision 30) | the platform's module flags | a client with `online_sales` OFF records no orders at all |
| The platform's time zone is `Africa/Cairo`; the agent's business numbers are per Cairo day | `project/settings.py`; design/observability.md §7.3 | the report's month is a Cairo calendar month |
| The agent already reports orders per day as `[{currency, count, amount}]`, the amount as a **float** | `observability/stats.py`; DATA_MODEL.md `BusinessDay` | good for the business page, not for money: the monthly report uses integer minor units (§2.2) and `BusinessDay` is used only to cross-check it (§2.6) |

## 1. Data model

A new app, `finance` (ARCHITECTURE.md §2 planned `commercial` for `Contract`, `Subscription` and `Payment`; this note
replaces that row with `finance`, and phase 4's "contracts, subscriptions, manual payments" move into the Revenue
phase). It reads `fleet` (clients, servers and their cost) and `monitoring` (`BusinessDay` for the cross-check), and
writes only its own tables. Every money amount is an **integer in minor units** with an ISO 4217 currency; one a person
chooses comes from the currencies list (§9.5).

### 1.1 Contract (versioned, never edited in place)

| Entity | Key fields | Notes |
| --- | --- | --- |
| `Contract` | → Client (`PROTECT`), number (a free reference from the signed paper, 40 characters, unique per client), ends_on (null: open-ended; set once, when the agreement ends, with a reason and step-up), created_by | one per signed agreement; its terms live in its versions |
| `ContractVersion` | → Contract, version (1, 2, …), starts_on (a version's end is its successor's `starts_on` minus one day, derived, never stored; the contract's end is `Contract.ends_on`), plan (a commercial name, 100 characters), → features `Package` (nullable: the package the plan is meant to give; display only), base_fee_minor (≥ 0, null: none), upfront_minor (≥ 0, null: not stated, so the balance is unknown; the one-off value the client hub's balance counts from, never invoiced by itself; `finance.hub_money`), currency, billing_period (`month`), payment_terms_days (null until FQ7 is answered), effective_from, signed_on, created_by, supersedes (→ ContractVersion) | **append-only**: a change is a new version with its own `effective_from`; no update and no delete through the application (a model guard and a database trigger, as for the audit table). At most one version in force on any date: versions of a contract have strictly increasing `starts_on` (a unique constraint per contract and a check that a new version starts after the newest), so a new version simply closes the previous one. A version whose `effective_from` has passed can be replaced only by a newer version, never removed |
| `CommissionTerms` | → ContractVersion (one-to-one, nullable side: absent means no commission), model (`percent`/`flat`/`tiered`/`hybrid`, §3), rate_bp (basis points, integer, null), tiers (a list of `{from_minor, rate_bp}`, at most 10, strictly increasing), minimum_minor, cap_minor (both nullable), base (`paid_orders`; a second base only if FQ2 adds one), currency | part of the version: it changes only with a new version. **No default in code or a migration** (§11: a default in panel Settings, empty until the Owner enters it, is copied into a new version). A version without terms, or terms whose rate is null, produces **no commission line** (§3.3) |

**The fleet fields.** `Client.contract_start` and `contract_end` (phase 2 PR 2a) stay. From F1 they become read-only
mirrors of the version in force, written by the finance service in the same transaction; a direct edit is refused
(`409 contract_managed_by_finance`) once a client has a contract. `support_until` and the support policy are not
touched (decision 7 and decision 23 read them).

**The plan** is a commercial name on the contract, and optionally the features package it is meant to give. Finance
never changes a package: choosing and signing a client's package stays with `features.manage` and `features.sign`
(decisions 27, 36). A difference between the contract's package and the client's chosen package is shown as a flag on
the client's finance page, never fixed automatically.

**The list** (`GET /api/finance/contracts/`, `finance.contract_list`) adds to each contract a `status`, its
`status_notes` and a flat `current` block. A status is derived on the Cairo day at every read, never stored:

| Status | When (the first that fits) |
| --- | --- |
| `ended` | the last day (`ends_on`) is before today |
| `draft` | no signing date up to today, on the current version or an earlier one; in force all the same: note `in_force_unsigned` |
| `awaiting_first_payment` | an upfront value above zero, and the client has no standing `upfront` payment (`finance.hub_money`'s reading) |
| `active` | everything else |

- Notes say what a status could not know: `not_started`, `upfront_unknown`, `payments_hidden`, `unclassified_payments`,
  `payment_in_other_currency`, `upfront_refunded`, `payment_of_other_contract` (a payment names no contract).
- `counts`: `all` = `active` + `draft` + `ended`; `awaiting_first_payment` is a part of `active`, as in the board, and is
  never added. `status=active` returns those rows too. Counts follow the client, search and plan filters, not `status`.
- `current` is the version in force, else the first to come (once ended, the last). `value_minor` is the upfront value
  (`value_kind` `upfront`), or the monthly base fee (`base_fee`) when the upfront value is unknown or zero.
- Parameters: `client`, `status`, `search` (client name), `plan` (one of `plans`), `offset` (pages of 200).

### 1.2 Invoice and credit note

| Entity | Key fields | Notes |
| --- | --- | --- |
| `Invoice` | → Client, → ContractVersion, number (null while `draft`), period_start, period_end, issued_on, due_on, currency, subtotal_minor, tax_minor, total_minor, status (`draft`/`issued`/`paid`/`overdue`/`void`), snapshot (the issued content as JSON), snapshot_sha256, → MonthlyReport (nullable: the exact report version the commission line used), created_by, issued_by, voided_by, void_reason, version | `draft` is editable. **Once issued it is immutable**: a model guard and a database trigger refuse any change to an issued invoice except the status moves below; nothing deletes it |
| `InvoiceLine` | → Invoice, kind (`base_fee`/`commission`/`adjustment`/`charge` (§4.6)/`tax`), description (a fixed template per kind, never free text from a platform), quantity, unit_minor, amount_minor, basis (flat JSON: for a commission, the base amount, the rate and the report's id and version) | frozen with the invoice |
| `CreditNote` | → Invoice, number (own series, §4.2), issued_on, lines, total_minor (> 0), reason (500 characters), issued_by, snapshot, snapshot_sha256 | the only way to reduce an issued invoice. Immutable once issued. The sum of an invoice's credit notes never exceeds its total (database check through a service lock) |

**Status moves** (one service function, like DATA_MODEL.md §2):

- `draft → issued` (finance.manage, step-up): number given, snapshot and its hash written, audit event with the hash.
- There is **no `paid` status** (it was planned here): whether an invoice is paid is derived from the payments allocated
  to it (§1.9), and the stored status keeps only the moves of this list.
- `issued → overdue`: by the daily sweep when `due_on` has passed and the invoice is not paid (§5).
- `issued`/`overdue → void` (finance.manage, step-up, a reason): only with no payment applied; the number is kept
  and shown as void (it is never reused). A paid invoice is never voided: a credit note and a refund payment instead.
- `draft` can be discarded (deleted): it has no number yet.

### 1.3 Payment

| Entity | Key fields | Notes |
| --- | --- | --- |
| `Payment` | → Client, kind (`payment`/`refund`/`reversal`), method (`bank_transfer`/`instapay`/`wallet`/`cash`/`other`), purpose (`upfront`/`revenue_share`/`other`; null: not classified, never guessed or backfilled; only `upfront` counts against the upfront value in the client hub's balance; a refund states its own, a reversal copies its row's), amount_minor (> 0), currency, fx_rate (EGP for one unit of the currency; null: not given, and always for EGP), received_on, reference (the bank or transfer reference, 100 characters, nullable), → reverses (Payment, for a `reversal`), recorded_by, recorded_at, note (500 characters) | **immutable from creation** (stricter than DATA_MODEL.md's "after 24 h", which this replaces): a mistake is undone by a `reversal` row that names the payment it cancels, with a reason, never by an edit or a delete. A payment's currency must equal its invoice's |
| `PaymentAllocation` | → Payment, → Invoice, amount_minor, → cancels, reason, recorded_by, recorded_at | which invoices a payment pays: §1.9 |

**The purpose can be classified or corrected later** without reversing the payment, whose row never changes: an
append-only `PaymentPurposeTag` per change (finance migration 0025), numbered per payment, the newest counting, an empty
one taking it back to what the row itself says. A reversal follows its row; a refund is classified by itself. Every read
uses the purpose as it counts now (`finance.payment_purpose`): the hub's balance, its unclassified rows and the revenue
share received, the default service (§1.8) and the payment reads. The hub's `balance_notes` says `unclassified_payments`
when such rows are left out of the balance, and `refund_without_payment` when more was refunded than paid towards the
upfront value (the balance is then above it).

**The rate of a payment** (`fx_rate`, finance migration 0031, `finance.payment_fx`): how many EGP one unit of its currency
was worth on the day, as the person entered it, held as an expense's is (numeric 20,10; a decimal string in the API) but
always to EGP. **Required for a new payment or refund in another currency** (400 `fx_rate_required`, checked last: after the
duplicate warnings and the step-up, whose proof it keeps). A row recorded without one before this rule stays valid and
shows no EGP worth, and so does its reversal: the column stays nullable. Refused for an EGP payment (400
`same_currency`). A refund names no payment, so it states the rate of its own day; a reversal carries its row's (an
insert trigger refuses another and copies a missing one). Every payment answer shows `fx_rate` and `converted`, the amount
in EGP minor units rounded once, half up, to whoever sees the amount. The profit and
loss converts the payment by it, and by the month's `FxRate` only when it has none (design/profit-and-loss.md); the finance
export shows both fields. Balances, allocations, settlement, shares and invoiced revenue do not read it.

`GET /api/finance/payments/` (`finance.payment_list`) lists the payments of all clients, newest day first, in pages of
200 (`offset`, `more`, `total`), with the filters `client`, `period`, `kind`, `method`, `purpose`, `service` and `search`
(client name). Reversed payments, refunds and reversals stay in it, marked by `reversed_by` and `kind`.

A payment or refund may carry receipts (owner, 25 Dec): a PDF or an image, 5 MB at most, kept in the database, never
changed or deleted, only marked withdrawn (`finance/payment_receipts.py`; SECURITY_AND_PERMISSIONS.md §6.2ze).
The bank reference is enough to find it in the bank.

### 1.4 MonthlyReport (the client's signed report, with its verification)

| Entity | Key fields | Notes |
| --- | --- | --- |
| `ReportSigningKey` | → Server (`PROTECT`), public_bytes (32 bytes), fingerprint (`sha256:` + 64 hex), state (`pending`/`trusted`/`retired`/`revoked`), first_seen_at, trusted_by, trusted_at, retired_at | the server's Ed25519 public key (§2.3). Never a private key: the private half exists only on the client server |
| `MonthlyReport` | → Client, → Server (the sender), period (the month's first day), version (1, 2, …), payload (the exact signed bytes), payload_sha256, signature (64 bytes), → ReportSigningKey, received_at, state (`accepted`/`superseded`), totals (the parsed per-currency totals, integer minor units), check (`ok`/`mismatch`/`no_daily_data`, §2.6), superseded_by | unique (client, period, version). The bytes are kept exactly as signed so the signature can be checked again at any time (`manage.py finance_verify_reports`). Kept for the life of the client |
| `MonthlyReportRefusal` | → Server, period (nullable), code, at | a counter for alerts; never the body |

### 1.5 Commission settings

`CommissionTerms` (§1.1) is the only place a rate lives. There is no global rate and no environment key. §3 lists the
models it can express.

### 1.6 Server cost per month, per provider

`Server.cost_amount`, `cost_currency` and `cost_period` (observability O1) hold only the cost in force now. A month's
cost needs the history:

| Entity | Key fields | Notes |
| --- | --- | --- |
| `ServerCostChange` | → Server, effective_on, amount_minor (null: no cost from that day), currency, period (`month`/`year`), provider (copied from the server at the time), plan (copied), changed_by | append-only; written by the existing cost endpoint (`POST /api/servers/<id>/cost/`, `servers.costs`) in the same transaction as the server's fields; F3 backfills one row per server from its current cost, dated the server's `created_at` |
| `ServerCostMonth` | → Server, month, → Client (the client the server served that month; null: inventory), provider, plan, amount_minor, currency, days_counted | computed for a closed month by a beat job on the 2nd day of the next month (Cairo), and re-computed on demand while the month's invoices are drafts. A yearly cost counts as one twelfth a month; a change inside a month is counted by days; rounding once per row (§9.5) |

A server that changed client inside a month is counted to each client by days. The dashboard groups by client and
by provider from these rows.

### 1.7 Exchange rates (only if FQ4 says so)

| Entity | Key fields | Notes |
| --- | --- | --- |
| `FxRate` | month, from_currency, to_currency, rate (decimal, 10 significant digits), entered_by, source_note (100 characters) | entered by hand (no rate API: decision 18); unique (month, from, to); a change is a new row with a later `created_at`, the newest wins, every change audited |

### 1.8 The service money is for

The company's services are `lms`, `khatwa_ai` and `vstream`. What the company spends already names one (the expense
ledger's lines); money in names one too, so that profit can be shown per service.

- **A payment or refund.** The service is said when it is recorded, or later. It is kept beside the payment, never on it:
  `PaymentServiceTag` (→ Payment, number 1, 2, …, service or empty, tagged_by) is **append-only** (model and triggers,
  finance migration 0024) and the newest tag counts, so a wrong or missing service is corrected while the payment, its
  money and the earlier tags stay as they are. An empty tag takes the last one back.
- **When no tag names a service:** the purposes `upfront` and `revenue_share` are `lms`. Any other payment is **not said**
  (null): it is shown apart in reports, never counted in a service by a guess.
- **A reversal** follows the row it cancels, later corrections included, and cannot be tagged. **A refund** names no
  payment (§1.3), so it is tagged by itself, as it states its own purpose.
- **An invoice line** derives its service, and nothing stores it: base fee and commission are `lms`, a service charge
  (§4.6) has its own, an adjustment has the one chosen when it was made (`lms` when none was). An adjustment never
  changes, so neither does the line's service. The issued snapshot does not carry it and does not change.

### 1.9 Which invoices a payment pays

`PaymentAllocation` (→ Payment, → Invoice, amount_minor > 0, recorded_by, recorded_at) links a part of a payment to an
invoice. One payment may pay several invoices, and one invoice may take several payments. It is **append-only** (model
and triggers, finance migration 0029): a mistake is undone once, by a new row that names the one it `cancels`, with a
reason, and copies its payment, invoice and amount. Payments and issued invoices themselves never change.

**Always a person's act.** Nothing is matched by itself. `GET /api/finance/clients/<id>/open-invoices/` offers the client's
open invoices, an exact amount first, as data only. Payments and invoices from before this table have no link: an old
invoice reads `unpaid`, and is swept as before, until a person links its payment.

**Rules** (`finance.allocations`, under the client's row lock; the triggers keep them too): one client; one currency,
nothing converted; a `payment` that is not reversed; an issued or overdue invoice; the allocations of a payment never
exceed its amount, and those of an invoice never exceed what is open on it. Too much is refused, never cut to fit: the
rest of a larger payment stays unallocated, shown on it as `unallocated_minor`.

**Settlement is derived, never stored** (`finance.settlement`, the one place with the rule). `due` = total − credit notes;
`paid` = the allocations that count (not cancelled, their payment not reversed); `open` = due − paid, never below zero.

| `settlement` | When (issued and overdue invoices; null for a draft and a void one) |
| --- | --- |
| `credited` | the credit notes cover the whole total |
| `paid` | nothing is open |
| `partly_paid` | something is paid and something is open |
| `unpaid` | nothing is paid and something is open |

- **A reversal** frees the payment's allocations by itself: the invoice is open again, and past its due date the next
  daily sweep warns again.
- **A refund changes no settlement.** It names no payment, so which invoice it gives back is not guessed. Whoever records
  it cancels the allocation if the invoice is to be paid again. `unallocated_minor` does not subtract refunds either.
- **A credit note after the payment** can leave more paid than due: `overpaid_minor`, shown and never negative. It
  stays until a person cancels the allocation and links the smaller amount.
- **Late means open.** A paid or credited invoice is not swept to `overdue`, raises no warning or proposal, and has
  `days_overdue` 0; becoming so clears the open ones. One already `overdue` keeps that status when it is paid (the moves of
  §1.2 are fixed), so every reader uses the settlement: `?status=overdue`, the Today page, the alerts. A partly paid one
  is still late, for its open amount.
- **Void:** refused while an allocation counts (409 `has_payments`; a trigger too).
- **Hidden totals** (§7.1). Without `clients.business_metrics`, an invoice with a commission line hides its paid, open and
  overpaid amounts too. Its allocations are left out on both sides, because a payment's amount next to "paid" would tell
  the total (`allocations_hidden`). The word `settlement` stays: it is no amount, and collecting needs it. Linking a
  payment to such an invoice needs the permission, as a refusal would let the total be probed.
- **Cash figures do not move.** The hub's balance and the profit and loss count payments, linked or not.

## 2. The signed monthly report

### 2.1 How it travels: the agent's channel, a new path

- The platform's reporting agent (design/observability.md §2.2, platform A3) sends it after the Cairo month closes:
  `POST https://hooks.<cp-domain>/hooks/monthly/`. **Same host, same token, same source-address rule** as
  `/hooks/report/` (observability §5.1): `Authorization: Bearer <key_id>.<secret>`, the token checked before the body
  is read, the report's `server` equal to the token's server, the request from the server's registered address.
- **A separate path, not the live-report path**: the live path allows one report per 50 s per server and caps late
  reports; a monthly report must not take a live report's slot. The edge (`deploy/edge/Caddyfile`, the `HOOKS_DOMAIN`
  site) routes this one more path, with a 32 KB body limit. The endpoint is added to the unauthenticated-endpoint list
  and the endpoint guard's allowlist (SECURITY_AND_PERMISSIONS.md §2), as `/hooks/report/` was.
- **Not a new outbound destination** (decision 18): the platform calls the panel, the panel calls nothing. The
  agent's only destination is already the panel's hooks host.
- **Limits:** 10 monthly requests per server per hour (more: `429`); the failure counting and blocking of §5.1 apply
  to requests without a valid token, on this path only.
- **Answers:** `204` accepted or already held (§2.4); `401` (bad token, no detail); `403 wrong_source`;
  `409 version_conflict`; `422 <code>` (schema, signature, period, key); `429`. Never an echo of the input.
- The agent retries a failed send once an hour from the 1st of the month until it gets `204`, and keeps the signed
  report on the server (a file per period) so a resend sends the same bytes.

### 2.2 Schema `edtech-monthly/1` (versioned JSON)

The body is an envelope: `{"payload": <base64url of the payload bytes, no padding>, "signed_by": "sha256:<64 hex>",
"sig": <base64url of the 64-byte signature>}`. The payload is compact JSON (UTF-8, no spaces), parsed only after the
signature is checked. The panel never re-serialises it to check it: it keeps and verifies the exact bytes, so no JSON
canonical form is needed.

| Field | Type and rule |
| --- | --- |
| `schema` | `"edtech-monthly/1"` |
| `server` | the server's id (as in the agent's report) |
| `client` | the client's slug (`^[a-z0-9]+(-[a-z0-9]+)*$`); must equal the server's client's slug |
| `period` | `YYYY-MM`; a closed Cairo month (§2.5) |
| `version` | integer ≥ 1; a correction is a higher version (§2.4) |
| `generated_at` | ISO 8601 UTC, at or after the period's end (Cairo) |
| `tz` | `"Africa/Cairo"` (any other value refused in `/1`) |
| `currencies` | list (≤ 5) of `{currency: ^[A-Z]{3}$, exponent: 0–3}`; each currency used below must be listed once |
| `days` | list (≤ 31 × 5 × 10 rows) of `{day, currency, method, paid_count, paid_minor}`: per Cairo day, per currency, per payment method, only days with a paid order. `method` `^[A-Z][A-Z0-9_]{1,19}$` (the platform's code, never a label); counts and minor-unit amounts are integers ≥ 0, each amount ≤ 10^13 |
| `totals` | list of `{currency, method, paid_count, paid_minor}`: must equal the sum of `days` exactly (refused otherwise, `422 totals_mismatch`) |
| `cancelled_count` | integer: orders cancelled in the period (they carry no money) |
| `pending_at_close` | integer: orders still `PENDING` at the period's end |
| `enrollments` | `{purchase, free, admin}`: access granted in the period, by source (counts only) |
| `refunds` | `null` (not measured: the platform has no refunds today) or a list like `totals` with `refund_count` and `refund_minor` (§3.4, FQ3) |

Strict, like `edtech-report`: unknown keys refused, every number an integer in its bounds, every string an enum or a
strict pattern, lists capped. The schema and the test vector (§2.7) live in both repositories.

**Privacy.** No student name, email, phone, address, user id, order id, order reference, transfer reference, proof
file, course title or any free text. Counts and sums per day, per method, per currency only (design/observability.md
§3). There is no field that could hold one: the schema has no free-text string. A day with one order still reveals
one order's amount on that day; that is the client's commercial data, not a person's, and it is read only with the
permissions of §7.

### 2.3 Signature: an Ed25519 key per server, inside the token's channel (chosen)

| | A: the agent's token alone | **B: token + an Ed25519 signature per server (chosen)** |
| --- | --- | --- |
| who may send | the server holding the token | the same |
| the stored report afterwards | a row anyone with database access can change; nothing proves the numbers came from the server | the exact bytes and signature are kept; anyone can re-check them later against the server's public key (`finance_verify_reports`), and an invoice cites the report's hash |
| a stolen token | can send a false report | can send a report only with the private key too, which lives elsewhere on the server (below) |
| a dispute with the client | "the panel says" | "your server signed these totals" |
| cost | nothing new | a key file on each server and a key pin in the panel (platform work: M2, §8) |

**Why B.** An invoice is a money claim on the client. Its commission line is computed from the report, so the report
must still prove itself after it is stored: a token proves who sent a request, then nothing. The signature costs one
key per server and reuses everything else of the agent's channel.

- **The key.** Generated on the client server by the platform's installer (Ed25519, `/etc/edtech/report-signing/`,
  root 0600; the agent container reads it through a read-only mount, as it reads its token). It never leaves the
  server and is never in the panel. It is **not** the features signing key (decision 36) and not the SSH key
  (decision 25): one key, one purpose.
- **Signed bytes:** `"edtech-monthly/1\n"` followed by the payload bytes (domain separation: a signature over another
  kind of message can never be a valid monthly report).
- **Pinning.** A server's first monthly request presents `signed_by` and, once, the public half (`"public": <base64url
  of 32 bytes>`, allowed when the panel has no trusted key for that server, or for a rotation, see below). The panel
  stores the key as `pending` and refuses the report with `422 key_pending`, storing nothing of it (§2.6): the agent
  resends; an Owner (or a holder of `servers.secrets`) trusts it on the server's page
  with a fresh step-up, comparing the fingerprint with the one the platform's installer printed on the server. Once
  trusted, the next resend is accepted. **Never trust on first sight**: a token thief cannot pin a key without that
  person.
- **From the panel's own prepare (GAP 4c; owner 16 Dec 14:12, the installer route).** The platform's setup makes the
  key once and prints `"report_key_fingerprint": "sha256:<64 hex>"` (`""` when it stopped before the key step; absent
  on older setups; anything else is ignored as absent, with a logged code) on its result line. "Prepare server" reads
  that line over the pinned root SSH session and, when the prepare ends `ok`, pins the fingerprint for the server
  (`ReportKeyPin`). The server's first key is then trusted **by the system** on first sight, only when: its
  fingerprint equals that pin, the server has no trusted key (a rotation candidate always waits for a person), no
  server has that fingerprint revoked, and the request's signature verifies. Audited `finance.report_key_trusted`
  (actor system, reason `prepare_pinned`, the prepare id, the fingerprint); the Server sheet says "trusted from Prepare
  server". Any other key (a server not prepared by the panel, a mismatch, an older setup) stays `pending` for a person
  as above.
- **Rotation and loss.** A new key is presented the same way (the `public` field is accepted while a trusted key
  exists, only as a rotation candidate: reports signed by it are refused until a person trusts it) and stays `pending`; trusting it retires the old one
  (old reports stay verifiable with the retired key). A suspected leak: `revoked`; reports signed with it are marked,
  never deleted. Trust, retire and revoke are audited (`finance.report_key_trusted`, `.retired`, `.revoked`: the
  server and the fingerprints).

### 2.4 Replay, duplicates and corrections

- **Same `(client, period, version)` and the same bytes:** `204`, nothing changes (an agent resend is harmless).
- **Same `(client, period, version)` and different bytes:** refused `409 version_conflict`, counted, and a **critical**
  alert "monthly report conflict" for the client (two different reports claim the same version: a broken agent or a
  forgery). The first one stays. Since FQ12 (decision 44), the other bytes are kept as a candidate once the signature
  and the schema pass, each with its own alert, and a `finance.manage` holder resolves the conflict on the "Resolve
  conflict" screen (step-up, audited); nothing closes it by itself (SECURITY_AND_PERMISSIONS.md §6.2y).
- **A higher version:** a correction. Accepted; the older version becomes `superseded` and stays stored. If an
  invoice already cites the older version, the invoice is **not** changed: the finance page shows "report corrected
  after invoicing" with the difference, and a `finance.manage` holder decides on a credit note or an adjustment line on
  the next invoice (§4.1). Nothing is changed automatically. How: §2.4.1.
- **A lower version than the newest:** `204`, ignored, counted.
- **Replay from another server or client:** refused by the token's server, the `server` field and the `client` slug,
  all three checked against the token's row.

#### 2.4.1 Corrected after invoicing, as built (`finance.corrections`)

For each issued or overdue invoice with a commission line, the lines are worked out again from the newest accepted data
of the month, each with its own contract version, days, minimum and cap, and compared with what was issued. It covers
the orders of a per-order commission too (§3.5): an order that arrives after the issue. **A difference is a state, not a
document:** no invoice, draft or amount changes by itself.

- **What is a difference.** One of money, in the invoice's currency and in minor units. Other sales under the same
  minimum or over the same cap are none. `difference = now - invoiced - order credits - settled`.
- **Order credits (§3.6) are no difference.** A billed order that is reversed is given back by itself. An order added is
  worked out beside it, so both together under a cap still add up. An order that another issued invoice billed is not
  added. An invoice from before finance migration 0026 has no such credit, so its whole count is compared.
- **Data in doubt changes nothing.** An open conflict of the accepted report's version, totals that do not match the
  events, or a sale in another currency leave the state as it was.
- **A student band** keeps the student count the line was issued with: the count is no part of the signed report.
- **The states:** `open`; `cleared` (the difference is gone, by itself); `settled`; `dismissed`.
- **Settled** by one credit note or one adjustment the person names: of the same client and currency, made after the
  difference was found, in its direction, used for no other correction, and not a note for reversed orders. Its amount
  may be another than the difference: that is the person's decision, and the whole difference then counts as settled.
  Later data opens it again with what is left only.
- **Dismissed** with a reason. Later data with another difference opens it again with all of it.
- **A void** ends it. What was settled for a voided invoice still counts for the month's next one: its adjustment is
  charged all the same.
- **Not covered:** an invoice issued without a commission line because its revenue share was missing (§3.3); a person
  confirmed that.
- **When it is looked at:** at each accepted report, each accepted sales total and each resolved conflict of the month,
  and every 15 minutes for the last 13 months. The job reads only invoices whose data changed since they were issued.
- **A finding never stops the data it is about.** If it fails, the report, the totals or the resolution is stored all the
  same, the error is logged with the invoice's id only, and the job looks again; there, one invoice that fails does not
  stop the others. A deadlock, a lock timeout or a lost connection is not hidden: the agent sends its report again.
- **Kept** as `InvoiceCorrection` (what was found, numbered per invoice) and `CorrectionClosing` (the decision), both
  append-only.

| Route | What |
| --- | --- |
| `GET /api/finance/invoices/<id>/` | `correction`: null, or `{id, version, state, since, found_at, currency, exponent, figures, invoiced, now, order_credits_minor, settled_minor, difference_minor, report, closed}`; `invoiced` and `now` are `{sales_minor, orders, commission_minor}`; `closed` is `{outcome, at, by, credit_note: {id, number, amount_minor}, adjustment: {id, amount_minor}, reason}` or null (the document's own amount may be another than the difference) |
| `GET /api/finance/corrections/?state=&client=&offset=` | the same, with `client`, `invoice` and `period`; `state` is `open` when not given; 200 a page and `more` |
| `POST /api/finance/invoices/<id>/correction/close/` | `{version, outcome, credit_note?, adjustment?, reason?}`: the correction's own `version`; the answer is the invoice |

**On the screen** (`features/finance/InvoiceCorrection.tsx`, `page/OpenCorrections.tsx`): the invoice shows what was
invoiced beside what the data says now, the difference, and the two decisions; Finance, Invoices lists the open ones above
the table. It offers only this client's credit notes and adjustments in the right direction and currency; whether one is too
old or already used is the API's to say. Settling makes no document: the credit note or the adjustment is written first.

Without `clients.business_metrics` every figure is null and `figures` is `"hidden"`. Then `closed` says the outcome,
when and by whom only: the document (its id or number finds its amount on another invoice) and the reason (free text) are
null. The audit event names neither; the decision's own row does.

### 2.5 Periods and late reports

- A report is accepted for a month that has **closed in Cairo**, from 00:00 on the 1st of the next month. The current
  or a future month: `422 period_open`.
- **Expected by the 3rd** of the next month (Cairo). None by then: a warning "monthly report missing" for the client
  (finance recipients only, §7.4); it clears when one arrives. A client with `online_sales` OFF still sends a report
  with empty lists, so a missing report is never confused with "no sales".
- **Late is accepted** up to 13 months back (the agent's spool covers outages). Older: `422 period_too_old`; a person
  can still enter the month's totals by hand as an adjustment with a reason (§4.1).
- A client's first month is its contract's first full or partial month; months before the first `ContractVersion`
  are refused (`422 no_contract`).

### 2.6 Verification and reconciliation

On receipt, in order: token and source (§2.1), envelope size, `signed_by` names a `trusted` key of this server,
signature over the exact bytes, then the schema, then the period, then version rules. Any failure stores nothing of
the body (a refusal row with the code only).

After acceptance, two checks, each a mark and never a block:

1. **Against the daily business numbers.** For each Cairo day, the report's paid count and amount per currency are
   compared with the `BusinessDay.orders` the agent sent that day (observability O5). Counts must match exactly;
   amounts within one minor unit (the agent's amount is a float). Any difference sets `check = mismatch` and shows
   the days on the finance page (to holders of `finance.view` **and** `clients.business_metrics` only); `no_daily_data` when the agent sent no business numbers for some days. Both values
   come from the same server, so this catches a broken generator, not a determined owner of the server (§9.1).
2. **Against Khatwa's own payments.** The commission invoice built from the report is reconciled against the payments
   recorded for it (§1.3): the invoice's paid status is the reconciliation. Payments to Khatwa never change the
   report.

### 2.7 Test vector

The vector uses the published key of RFC 8032 §7.1 "TEST 1" (its private half is printed in the RFC; it is a test key
only, and no server may use it: the panel refuses that fingerprint outside tests). Currency `XXX` (ISO 4217 "no
currency"); the numbers are made up. F2 adds this vector as `backend/finance/schema/monthly-v1.json` and the
platform's PR M1 adds the same file.

RFC 8032 TEST 1 public half (hex): `d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a`

`signed_by`: `sha256:21fe31dfa154a261626bf854046fd2271b7bed4b6abe45aa58877ef47f9721b9`

The payload bytes (one line, exactly as signed after the `edtech-monthly/1\n` prefix):

```json
{"schema":"edtech-monthly/1","server":"00000000-0000-4000-8000-000000000001","client":"example","period":"2026-11","version":1,"generated_at":"2026-12-01T00:05:00Z","tz":"Africa/Cairo","currencies":[{"currency":"XXX","exponent":2}],"days":[{"day":"2026-11-03","currency":"XXX","method":"INSTAPAY","paid_count":2,"paid_minor":30000},{"day":"2026-11-17","currency":"XXX","method":"DUMMY_WALLET","paid_count":1,"paid_minor":15000}],"totals":[{"currency":"XXX","method":"DUMMY_WALLET","paid_count":1,"paid_minor":15000},{"currency":"XXX","method":"INSTAPAY","paid_count":2,"paid_minor":30000}],"cancelled_count":1,"pending_at_close":0,"enrollments":{"purchase":3,"free":1,"admin":0},"refunds":null}
```

`payload_sha256`: `1bcae504f9069ab9a1ac7532311b3229634a6d857f642f38e8157c778c68c194`

`sig` (base64url): `em9yojEM9ZZx24MsAcu1xRVS015SpEUTQsl8DCcSQvaECUuhbLinwg7MsKo0O11fCXS6XOIBn-1JFRR8lhP2BA`

The vector's tests, in both repositories: it verifies; one changed payload byte fails; the same payload without the
`edtech-monthly/1\n` prefix fails; `totals` that differ from `days` by one minor unit is refused; an added key
(`"student_count"`) is refused; `tz` other than Cairo is refused.

## 3. Commission (an OWNER decision: FQ1 to FQ3)

### 3.1 The options

| Model | The month's commission | For | Against |
| --- | --- | --- | --- |
| **A. Percent** of gross paid orders | `base × rate` | grows with the client; simple to explain | zero in a month without online sales; a client with `online_sales` OFF, or one who grants access by hand (`ADMIN` enrollments), pays nothing |
| **B. Flat** monthly fee | a fixed amount | predictable; needs no report at all | Khatwa does not share in a large client's growth |
| **C. Tiered** percent | each band of the base at its own rate (marginal, like income tax), or the whole base at the rate of the band it reaches | rewards growth on one side or the other | harder to explain; the "whole base" form jumps at a band edge |
| **D. Hybrid** | `max(minimum, base × rate)`, or `flat + base × rate` | a floor protects Khatwa's server and support cost; the percent shares growth | two numbers to agree per client |

Each may add a **cap** (a monthly maximum) and a **minimum**. The contract's base fee (§1.1) is a separate invoice line
whatever the model.

**Recommendation: D as `max(minimum, base × rate)`**, with base = gross paid orders of the month from the accepted
report, in the report's currency, a minimum per contract, and no cap by default. The floor covers the months and the
clients a percent alone misses (`online_sales` OFF, sales granted by hand); the percent follows the client's growth.

### 3.2 Definitions the code fixes (and the owner can change)

- **Base:** the sum of `totals.paid_minor` of the newest accepted report version at invoice time, per currency.
  Cancelled and pending orders are not in it. `ADMIN` and `FREE` enrollments are not in it (they carry no money):
  FQ2 asks whether they should be.
- **Rate** in basis points (integer, 1 bp = 0.01 %), so no float exists anywhere in the calculation.
- **Currency:** the commission is computed in the report's currency. If that differs from the contract version's
  currency, no commission line is generated and the draft shows "currency differs from the contract" (FQ4).
- **Pro rata:** a contract version starting or ending inside a month uses only the report's days inside it (the
  report is per day, so this is exact); a minimum is pro rata by days.

### 3.3 No rate, no line

The commission is computed only when the version in force has `CommissionTerms` **and** every number its model needs
is set. Otherwise the draft has no commission line and says why ("no commission terms on this contract"). There is no
default in code, settings, fixtures or migrations; a guard test fails on a literal rate in `finance/` outside tests.

**Never in silence.** A draft whose contract has terms but which misses some revenue share is issued only when the
request names every reason, in `confirm_missing_commission` (one code, or a list). Else 409: the code is the first reason
not named, and `missing_commission` lists them all. The names are in the audit event (`confirmed_missing`).

| Reason | Asked | Why |
| --- | --- | --- |
| `no_terms` | no | the contract has no commission terms: nothing is missing |
| `rate_not_set` | yes | the terms were recorded without their number |
| `model_retired` | yes | the stored model is no longer computed |
| `student_count_source_not_chosen`, `student_count_missing`, `negotiated_band_without_rate` | yes | the band or its rate is unknown |
| `report_missing` | yes | no accepted report; a minimum is not billed either |
| `currency_differs` | yes | sales, terms or a part of the month are in another currency |
| `orders_not_reported`, `not_reconciled` | yes | the orders cannot be counted (§3.5) |

`order_credit_carried` (§3.6) is not a missing share: not asked.

### 3.4 Refunds (FQ3)

The platform has none today (§0). When it adds them, the report's `refunds` list carries them. Recommendation: a
refund reduces the base of the month it was made in (not the month of the sale); the month's base never goes below
zero (a negative remainder is carried to the next month's base, at most 3 months, then dropped); the minimum still
applies. Until the platform reports refunds, the draft shows "refunds not measured".

### 3.5 A fixed amount per paid order (owner, 24 Dec)

An option for an exceptional deal: a contract version's terms may be `model: per_order` with `per_order_minor` (integer
minor units of the terms' currency) **in place of** a percentage. The default stays a percentage; the Settings' default
terms never use it (400 `per_order_not_default`), and it takes no rate and no bands (400 `rate_with_per_order`; an amount
on another model: 400 `amount_not_per_order`; the database checks the same). The month's commission is
`per_order_minor × orders`, then the minimum (pro rata) and the cap, if the terms have them.

**Which orders count** (`finance.orders`): each order paid on the version's Cairo days, through a gateway or by a manual
payment the client's staff approved, with an amount above zero and not reversed.

**The source** is the platform's signed sales events, checked against its signed sales totals, **not the monthly report**:

| | Sales events (`edtech-sales/1`) | Monthly report (`edtech-monthly/1`) |
| --- | --- | --- |
| Manual payments approved by staff | in it: every change of an order to PAID is one `paid` event | in `paid_count` |
| Access given without an order (`ADMIN`, `FREE`) | no event | not in `paid_count` |
| Orders of zero amount | told apart (each event has its amount) | **not told apart**: counted in `paid_count` |
| Reversals | told apart (a `reversed` event with the order's reference) | **not known** (`refunds` is null) |

**No sure count, no line:** the draft says `orders_not_reported` when no signed totals were made after the month ended
(also while the sales receiver is off), and `not_reconciled` when the events do not match them or the platform finds a
paid order without its event. An order above zero in another currency gives `currency_differs`. With one of the first
two, nothing of the commission is billed, the minimum included, and that month is not billed for it later. The draft is
issued only when a person names the reason (§3.3).

**Reversals.** An order whose reversal is held when the draft is built does not count, whichever month the reversal is
in. The line's basis keeps `order_count`, `per_order_minor`, `reversed_count`, `zero_count` and the signed totals used
(`sales_totals_id`, `through_seq`). A reversal after the issue is a credit on a later invoice (§3.6).

The client hub's card shows the same count for the month so far (`per_order_minor`, `order_count`,
`reversed_order_count`), under the same rule.

### 3.6 An order reversed after it was billed (owner, 24 Dec)

**What was billed is stored, not recounted.** The basis of a line (`sales_totals_id`, `through_seq`) cannot rebuild the
exact orders: which reversals were held when the draft was built is not in it. So issuing an invoice writes one
`BilledOrder` for each order a per-order line counted (the line and the signed `paid` event; append-only, with
triggers). It is beside the invoice: the snapshot and its hash are as before.

**The credit.** When a signed `reversed` event comes after a billed `paid` event, the client's contract draft of a later
month, in the same currency, gets one `order_credit` line for each billed line. For that billed line:

    credit = what it billed - what it would have billed without its reversed orders - what was credited already

with the terms it was billed under. Under a minimum or over a cap, the credit is therefore only what the month would
have cost less (it can be nothing), and never more than was billed. An order billed in January, reversed, then paid again
in February is billed on both invoices and credited once: once in total.

- "Credited already" is read from the credit lines of issued and overdue invoices, so a voided invoice's credits are
  owed again. An invoice whose orders a later invoice credits is not voided (409 `orders_credited`): credit the rest, or
  void the later one first.
- **A credit note on an invoice with an open order credit** says what it is for: `for_reversed_orders`, true or false
  (without it: 409 `order_credit_open`, with `open_minor`). It is stored on the note and is in its snapshot.
  - `true`: at most the open credit (409 `credit_exceeds_order_credit`), and it settles that much of it. A draft that
    already carries the credit is out of date and is not issued before it is rebuilt.
  - `false`: it is for something else. The order credit stays owed in full.
  - Not asked when nothing is open; `true` is then refused (400 `no_order_credit`). Such notes, and older ones, hold
    null, settle nothing, and their snapshots are as before.
  - Notes of every kind and order credits together never give back more than the invoice charged.
  - The database also refuses, whoever writes, order credits and `true` notes that add up to more than the invoice billed
    for its reversed orders (finance migration 0028). That they are not more than is owed, after the minimum and the cap,
    is the service's check.
- **Reversed and paid again inside the days the line billed:** the order still belongs to that month, and no other invoice
  will bill it, so it is not credited.
- **Invoices issued before finance migration 0026 get no automatic credit:** the orders they billed were not recorded, and
  are never guessed.
- **Never a negative invoice.** The credit takes at most what the rest of the draft adds up to; what is left stays owed
  for the next one, and the draft says so (`order_credit_carried`). A negative invoice would be a payment to the client
  that nothing in the panel records, and splitting it keeps every invoice payable and every number explained.
- **No later contract invoice in that currency** (the contract ended, or changed currency): the credit stays open. The
  billed invoice's own page shows it (`order_credits.open_minor`), and a person issues a credit note with `for_reversed_orders: true`.

## 4. Invoices

### 4.1 Generation

- A beat job on the **3rd of each month** (Cairo, after the report is due) makes one **draft** per client with a
  contract version in force during the closed month: the base-fee line (pro rata by days if the version started or
  ended inside the month), the commission line if §3.3 allows it, and a line per open adjustment.
- **Idempotent:** at most one non-void contract invoice per (client, period), and one per (client, period, currency)
  with the service charges' own (§4.6) (partial unique indexes); running the job again
  rebuilds a draft **only if no person has edited it** (a draft carries `edited_by`/`version`; an edited draft is left
  as it is and marked "newer data available", and a person rebuilds it on purpose), and never touches an issued
  invoice.
- A missing report leaves the commission line out with "report missing"; a person may wait for it or issue without it.
- **Adjustments** (`finance.manage`, step-up, a reason): a signed amount added to the next draft, for a report
  corrected after invoicing (§2.4) or a month older than 13 months (§2.5). Audited.
- **Tax** lines are off until FQ5 is answered (a tax line kind exists; no rate exists).
- A person reviews and **issues** (step-up). The job never issues.
- **Answered (§11):** no tax line at all while Khatwa is not tax-registered; issuing is on.

### 4.2 Numbering (FQ5)

Recommendation: **gapless per calendar year**, `INV-<year>-<4 digits>` and `CN-<year>-<4 digits>` for credit notes,
given **at issue** (drafts have no number), from a counter row per (series, year) locked in the issue transaction, so a
failed issue never burns a number; a void keeps its number. Whether Egyptian law requires gapless numbering, a
specific format, the tax registration number, or issuing through the Egyptian Tax Authority's e-invoicing system is
not known to this note: FQ5 asks the owner to confirm with the accountant **before the first invoice is issued**.
Until then F5 can build and test everything, and issuing stays off by a code flag. **Answered (§11, decision 42):**
format (1), issuing on, no tax line; the flag stays only to switch issuing off if the accountant later says so.

### 4.3 What an issued invoice is

The snapshot is the complete issued content (seller and client legal names, lines, totals, dates, the report's hash)
as JSON, **with a random 32-byte salt** (so that `snapshot_sha256` in the audit log cannot be brute-forced back to a
small invoice's amount); `snapshot_sha256` is written into the audit event `finance.invoice_issued`, which is in the hash-chained
audit log (decision 16). The invoice page renders the snapshot, never the live rows, so a later change to a client's
name does not change an issued invoice. The Settings' **invoice footer** (one line of plain text, one text for every
reader, no Arabic and English pair, like the company name) is copied in as `footer` when an invoice is issued; with no
footer set the key is left out, and a snapshot without it, older ones included, reads as "no footer". The **company
name** is copied the same way, as `seller.name`, and the email names that seller even after the Settings' name changes.
A **credit note** copies both the same way when it is issued, from the Settings of that moment. Without a company name
in the Settings neither is issued (409 `company_name_missing`). A document whose snapshot has no name (every older one)
uses the Settings' name of today in its email; its snapshot never changes. `manage.py finance_verify_invoices` re-hashes every snapshot and compares it
with its audit event.

**Only an up-to-date draft is issued.** Issuing works the draft's lines out again first. When they differ, nothing is
issued: the draft is marked `newer_data` and the answer is 409 `stale_draft`; a person rebuilds it (its adjustments stay)
and looks again. For a client without per-order terms this refuses only when, since the draft was built:

- a report of the month was accepted that gives other commission numbers (or the first one came);
- a service charge in the invoice's currency was recorded, reversed, billed elsewhere or freed by a void;
- an adjustment of the client in that currency was added on, issued with, or freed by the void of another invoice;
- a contract version was added, or the contract ended, inside the month;
- the student count of the month, or its source in the Settings, changed (student bands).

A newer source that says the same is no difference: when only the signed totals or the report version behind a line
changed (`sales_totals_id`, `through_seq`, `report_id`, `report_version`), the draft takes the newest one and is issued,
so the snapshot names it. The beat does the same, and does not mark an adjusted draft for that.

Before, such a draft was issued as it was, except when it carried an adjustment or a charge that was no longer open.
Otherwise the invoice is the same, byte for byte but for its salt.

### 4.4 How an invoice reaches the client (FQ6, decision 22)

Decision 22 forbids the panel building a PDF or a file, and print used as an export. Options:

1. **An email whose body is the invoice** (HTML and plain text), sent by the panel to the client's billing contact
   through the configured SMTP server (already allowed by decision 18). No attachment, no file. The client can print
   their own email.
2. **The Teacher Panel** (phase "After"): the client signs in and reads its invoices there. Not built yet.
3. **A named exception to decision 22**: a server-rendered PDF of an issued invoice only, sent by email, with its own
   guard exception. Needed if the law or the accountant requires a PDF (FQ5).
4. **Staff send it by hand** from their own mail, reading the panel's page. Nothing in the panel changes.

**Recommendation: 1 now, 2 when the Teacher Panel exists; 3 only if the accountant requires a file.** Each sent
email is recorded (`finance.invoice_send_started`, then `finance.invoice_sent`: invoice number, contact id; never the address in the audit, as client
contacts are personal data, decision 20).

**The rules the code fixes (PR F9, option 1):**

- **who receives it:** there is no billing flag. The sender picks one of the client's contacts that has an email
  address (`fleet.ClientContact`), shown masked as the panel masks contacts; reading them needs the client's contact
  permission (`clients.view` or `clients.manage`), else 403 `contacts_hidden`. A client with no such contact cannot
  be sent to ("Add a contact with an email to this client first.");
- **who sends it:** `finance.manage` and a fresh step-up `finance.send`; an invoice with a commission line also needs
  `clients.business_metrics`, as issuing or crediting it does. Only an issued or overdue invoice (a draft:
  `not_issued`; a void one: `invoice_void`), or one of its credit notes, sent the same way;
- **the email:** rendered from the issued snapshot only (§4.3), never from live rows: plain text and HTML, inline
  styles, no image, no tracking pixel, no link. Subject "Invoice <number> from <company name>" (a credit note: "Credit
  note <number> from ..."), never an amount. The company name is the document's own snapshot's (§4.3), else the finance
  Setting; with neither, nothing is sent (`company_name_missing`). The Settings hold no payment instructions yet: the body says
  "Please pay by <due date>, quoting <number>";
- **the record:** every send, a resend too, is one `InvoiceSend` row (the invoice, the credit note or none, the
  contact's id, who, when, the outcome). It is written **before** the email goes out, as `sending`, in the transaction
  that spends the step-up (audited `finance.invoice_send_started`), and moves once to `sent` or `failed` after the
  attempt (audited `finance.invoice_sent` with the result); nothing else ever changes (model and trigger). A crash in
  between leaves a `sending` row, never an email with no record: shown "Sending…", and after 5 minutes "Not
  confirmed" with a sentence to check the mailbox. A mail server that refused it or could not be reached gives
  `failed` and a plain sentence, with no address in the log. A failed send has spent its step-up: trying again asks
  for a fresh code;
- **dates** in the email are in words ("30 Nov 2026"), never ISO, the lines' spans included.

### 4.5 Due date and the overdue rule (FQ7)

`due_on = issued_on + payment_terms_days` of the contract version. Overdue from the day after `due_on` while something is open (§1.9).
Recommendation: **14 days** of payment terms, and a suspension proposal after **30 days** overdue (§5). **Answered
(§11):** both live in panel Settings with the defaults 14 and 30; a contract version may set its own payment terms.

### 4.6 Service charges (extras billed on the next invoice)

When staff approve something extra for a client (first: a pack of Khatwa AI minutes), its price becomes a line of that
client's next invoice. Nothing is charged automatically: a person still reviews and issues the draft.

- **`ServiceCharge`**: → Client, service (`lms`/`khatwa_ai`/`vstream`), kind (`extra_minutes`), quantity, amount_minor
  (> 0, the whole price), currency, charged_on (Cairo), source and source_ref (unique together: recording twice returns
  the first), created_by. **Append-only**, with triggers; undone once by a `ServiceChargeReversal` with a reason. The app
  that approves the purchase records it (`finance.charges.record`) after its own permission and step-up checks.
- **Billing.** A draft being built or rebuilt takes every *open* charge in its currency: not reversed, and on no issued
  or overdue invoice. Which invoice carries a charge is read from the lines, so a void opens its charges again. A draft
  whose charge was reversed or billed elsewhere meanwhile is not issued (`stale_draft`: rebuild it).
- **Another currency** (approved by the Supervisor): currencies are never added or converted, so charges in a currency
  other than the contract's go on a second, `charges_only` invoice of the month. It takes the contract version, period
  and payment terms of the month. At most one non-void invoice per (client, month, currency), and still one contract
  invoice per (client, month). A charge already waiting on an earlier month's draft does not start a new second draft.
- **No contract version in force in the month:** no invoice is made, because an invoice always names the contract it is
  billed under and takes its terms from it. The charge stays open and is shown as `pending`, `waiting_for: contract`; the
  first draft of a month with a contract takes it, however old it is. Finance readers and Owners get one alert per client
  meanwhile (`finance.charge_waiting`: in-app and email, no amount, linked to the client's finance page). It opens when
  such a charge is recorded, when a contract ends, or at the daily check; it clears when a coming invoice can carry the
  charge or the charge is reversed.
- **Contract moved to the charges' currency** after the month's second invoice was made: the contract invoice cannot be
  built or rebuilt in it (409 `currency_invoice_exists`; the beat marks the draft) until the second is issued and voided.
- **Reversal** (`finance.manage`, step-up `finance.invoice`): refused while an issued invoice carries the charge (409
  `charge_invoiced`): void that invoice or issue a credit note.
- **Overdue and suspension (§4.5, §5) are unchanged and per invoice:** an unpaid second invoice warns, and proposes a
  suspension after the same number of days, by itself. A client can so have two proposals for one month.
- **Revenue (§6)** counts it in its own currency. A client's month with revenue in two currencies has no margin
  (`several_currencies`), as before. It is not part of the client hub's upfront balance.

## 5. The link to suspension (a proposal only)

- **Day 1 overdue:** a warning "invoice overdue" to finance recipients (§7.4): client name and invoice number, never an
  amount.
- **N days overdue** (FQ7; Settings, default 30 days, §11.2): a **proposal** alert to every Owner: "consider suspending <client>: invoice
  <number> is N days overdue", with a link to the client's suspend action (PR 3i). In-app and email; not Telegram
  (decision 12 keeps Telegram for critical technical alerts).
- **Never automatic.** Nothing in `finance` calls the suspend service, signs a features file or changes
  `Client.status`; an import-linter contract forbids `finance` importing `features` or the suspend service. A person
  uses 3i with its own permission (`clients.suspend`), reason, step-up and ceremony (design/phase-3.md §4.1).
- The proposal **clears** when the invoice is paid, voided or fully credited. An Owner may **dismiss** it with a reason
  (audited `finance.suspension_proposal_dismissed`); it returns after 7 days if still overdue.
- **Un-suspension** after payment is also a person's act; finance shows "paid since suspension" on the client page.

## 6. The revenue dashboard

### 6.1 What it shows

Per client and month (the last 12 closed months): **revenue** (issued invoices' totals minus credit notes, by issue
month; paid and outstanding shown apart), **server cost** (`ServerCostMonth` of the client's servers), and **margin**
(revenue − cost, when both are in one currency). Fleet totals per currency, cost per provider. Inventory servers (no
client) appear as their own "unassigned" row, so the fleet's cost is complete.

**The rules the code fixes (PR F8, the Supervisor's answers of 10 Dec):**

- an invoice counts in the month of its `issued_on`, while it is `issued` or `overdue`; a **void** invoice is left out;
- a **credit note reduces the month it was issued in** (`CreditNote.issued_on`), not its invoice's month, as FQ3's
  refunds reduce the month they are made in; a void invoice's credit notes are left out with it. A month can be
  negative;
- payments, refunds and reversals never change revenue (they are cash, not invoicing);
- **paid and outstanding are not shown apart here yet** (`payments_linked` is false): what is paid on an invoice is on the
  invoice pages (§1.9).

### 6.2 Who may see it

- The page and its API need **`finance.revenue`** (§7) **and** `clients.business_metrics` (decision 33: revenue per
  client is a business number). Without either: `403`, and no nav item.
- The cost and margin columns (and the per-provider and fleet cost) need **`servers.costs`** as well (O1's rule: cost
  is read only with it) **and the cost API's own rule** (`finance/server_costs.py` `cost_scope`, the one check both
  use): `servers.costs` reads the cost of the servers its holder can see with a server read permission, and
  `servers.costs` alone reads none. Without either the answer **carries no cost, margin or provider field** at all
  (not hidden in the browser): margin minus revenue would give the cost. The costs added are those of the servers
  `cost_scope` gives, no other.
- **A blocker:** any answer or page that shows these numbers without the permissions above. Tests read every finance
  answer as a user lacking each permission in turn.

### 6.3 Currencies (FQ4)

Revenue is likely in the clients' currency and server cost in the provider's (decision 37). The panel calls no rate
API (decision 18). Recommendation: show each currency apart, and compute a converted margin only from a **monthly rate
entered by hand** (`FxRate`, §1.7, `finance.manage`, audited); a month without a rate shows "no rate" instead of a
margin.

**The rules the code fixes (PR F8):**

- the margin is in the client's **revenue currency**; a month with revenue in two currencies has none ("several
  currencies"); a month with cost only (the unassigned row) has it in the cost's currency;
- a cost in another currency is converted with the month's **newest** rate **from the cost's currency to the revenue
  currency**, in that exact direction only: a rate entered the other way round is never inverted. No such rate: the
  month shows "no rate" (naming the currency) instead of a margin;
- the converted cost is summed exactly and **rounded once per client and month**, `ROUND_HALF_UP` to the revenue
  currency's minor unit (§9.5); margin = revenue − that cost, both integers;
- a rate is entered with `finance.manage` and a fresh step-up (`finance.fx`), names the rate it replaces (428/409),
  and is **append-only** (a change is a new row; the newest wins). The audit event `finance.fx_rate_set` carries the
  ids, the month and the currencies, never the rate.

### 6.4 Nothing leaves the page

No export, download, copy-all or print button (decision 22); charts are drawn in the page; no number in an alert, an
email subject, a Telegram message or a log line.

### 6.5 The Finance page's cards and its Revenue tab

`finance/share_overview.py`, read only. The API gives every figure; the page adds, subtracts and divides nothing.

- `GET /api/finance/overview/`: `collected` and `revenue_share` for the current Cairo month, and `owed` as of today.
- `GET /api/finance/revenue-share/?month=YYYY-MM` (default: the current month; a later one is a 400): `results` per
  client, `totals` per currency, `clients` (how many are reconciled, need review, are pending or did not report), and
  `series`: our share in each of the last 12 months, the current one included, whatever month was asked.

**Collected**: payments minus refunds by `received_on`, for any purpose; a reversed row and its reversal are both left
out, as in the profit and loss. It is compared with **the same days** of the previous month (`compared_with`: its
`basis`, `from`, `to` and `whole_month`, for the label), because a part of a month against a whole month always looks
like a fall. `change_bp` is null when the previous figure is zero or below.

**Owed**, per currency: `due` is everything open on issued invoices (total less credit notes and the payments linked,
§1.9), with the number of invoices; `overdue` is **the part of `due`** whose due date has passed, with `oldest_days`.
The two are never added. Without `clients.business_metrics` the amounts are null and only the counts and days are given;
without `finance.view` it is hidden.

**Our share** says its `source` for each client and month:

| `source` | when | from |
| --- | --- | --- |
| `billed` | the month's contract invoice is issued or overdue | its commission lines, as issued; `corrected` when an order credit or a credit note came later (not subtracted) |
| `estimated` | any other month, the current one always | the client hub's own computation (`hub_money.share_of`) on the newest signed totals; the invoice uses the signed monthly report, so it can differ |

A total or a point of the series is `billed` only when all of it is; else it is `estimated` with `billed_minor` and
`estimated_minor` beside it. A share that is owed but cannot be worked out is null, never zero, and is counted in
`incomplete_clients` (so is an estimate for a closed month on totals made before the month ended). `base_minor` is the
sales the share was taken from; `rate_bp` is given only when that one rate explains the whole amount (no minimum or cap
applied, no fixed fee).

**Reconciliation** (`matched`, `mismatch`, `pending`, `no_report`) compares the **sales events held here with the
platform's signed totals**. It does not compare the share with the money received: a payment names no month it pays
for. `gap` is given only for a mismatch: per currency the signed totals minus the events, paid and reversed, and
`amount_minor`, the two differences added without their signs.

Currencies are never added or converted. Sales figures need `finance.view`, `sales.view` and `clients.business_metrics` (scope
`all`), else `{"amounts": "hidden"}`; `finance.record_payment` alone opens the collected card only.

## 7. Permissions, step-up, audit, notifications

### 7.1 New permissions

They replace catalog v0's planned `contracts.*`, `subscriptions.*` and `payments.*` rows (SECURITY_AND_PERMISSIONS.md
§6.2), which were never registered in code.

| Permission | Scopes | Dangerous | What |
| --- | --- | --- | --- |
| `finance.view` | all | no | a client's contract, invoices, credit notes and payments. **The commission line's base (the client's gross sales of the month), the commission amount and the invoice total that reveals it, and the reconciliation's mismatch days are shown only with `clients.business_metrics` as well** (decision 33 (3): order amounts are business numbers); without it the invoice shows the base fee and the other lines, and "commission: hidden". **So are the commission terms' numbers** (rates, bands, tiers, minimum and cap; Supervisor, 15 Dec 21:55): with the base fee and a payment's amount, which `finance.view` reads, they let a reader work back to the client's sales. Without the permission the contracts read and the client's plan leave them out and show the model with "commission: hidden". **The Settings' default terms are hidden the same way** (Supervisor, 16 Dec 00:05), and a writer without the permission may not change them (403): copying the default into a new version still works, server-side |
| `finance.manage` | all | **yes** | contract versions and commission terms, drafts, issue, void, credit notes, adjustments, exchange rates; sending an invoice |
| `finance.record_payment` | all | no | record a payment or a reversal |
| `finance.revenue` | all | no | the revenue dashboard (with `clients.business_metrics`; cost and margin also need `servers.costs`) |

- The **Transactions tab** is the client's invoices, credit notes, voids, payments, refunds and reversals in one dated
  list, read from the invoice and payment reads with their own rules (Supervisor, 15 Dec 21:25; PR F7b). It replaces
  this note's earlier "the monthly report's days and methods": those stay unshown on the client page.
- The client page's **Servers** and **Releases** tabs use the existing readers (`servers.view`, `releases.view`): the
  finance page grants nothing new there, and a tab is absent without its permission (decision 21). Releases shows
  `releases.view` holders what each server runs (`GET /api/clients/<id>/running/`: each server's label and release
  only); its deploy history needs the deployments' readers.
- **Trusting a report key** (§2.3) needs `servers.secrets` (dangerous, step-up), like report tokens.
- **Default roles (FQ8).** Recommendation: Owner only at install; a "Finance" role created by the owner later (it is in
  PHASES.md's Later list) with `finance.view`, `finance.record_payment` and `clients.business_metrics`. Admin's "all
  `clients.*`" does not include `finance.*`.

### 7.2 Step-up (fresh TOTP, single use) for every money write

Purposes: `finance.contract` (new contract version or terms), `finance.issue` (issue an invoice or a credit note),
`finance.void`, `finance.adjust`, `finance.payment` (record or reverse), `finance.fx`, `finance.report_resolve`
(choose between conflicting monthly reports, FQ12), `finance.report_key` (trust,
retire, revoke). Drafts are not money writes and need no step-up. Every write carries the object's version (`428`,
`409 stale_version`), as elsewhere.

### 7.3 Audit events (flat details; ids, numbers and hashes, **never an amount**)

`audit.view` holders are not finance readers, so amounts stay out of the audit log: `finance.contract_version_created`
(client id, contract id, version), `finance.commission_terms_set` (version id, model, `has_rate` true/false),
`finance.invoice_drafted`, `finance.invoice_issued` (number, `snapshot_sha256`, report id and version or null),
`finance.invoice_voided` (number, reason code from a fixed list; the free text stays on the invoice, not in the audit event, so it cannot carry an amount into the log), `finance.credit_note_issued` (number, invoice number, `snapshot_sha256`),
`finance.adjustment_added` (client, the draft's invoice id; no amount), `finance.charge_recorded` / `finance.charge_reversed` (charge id, client id, service, kind; no amount or quantity), `finance.payment_recorded` (payment id, invoice number or null, method),
`finance.invoice_correction_found` / `finance.invoice_correction_closed` (§2.4.1: ids, number, month, whether it differs or the outcome; no amount or reason), `finance.payment_reversed` (payment id, the reversed payment id; no amount), `finance.payment_allocated` / `finance.payment_allocation_cancelled` (allocation, payment, invoice and client ids, the number; no amount or reason), `finance.invoice_send_started`, `finance.invoice_sent`, `finance.monthly_report_accepted` (client id, period, version,
`payload_sha256`, check), `finance.monthly_report_refused` (server id, code), `finance.report_key_trusted` /
`retired` / `revoked`, `finance.fx_rate_set` (month, currencies), `finance.suspension_proposal_opened` / `dismissed`,
`fleet.server_cost_changed` (server id). Refusals of money writes are recorded as refused.

### 7.4 Notifications

Finance alerts (report missing, report conflict, invoice overdue) go **only to holders of `finance.view` and to
Owners**, in-app and email, with the client's name and the invoice number and never an amount. The 3a alert model
sends to `alerts.view` holders today; F6 adds a recipient permission to an alert kind, so operators do not see a
client's payment state. "Corrected after invoicing" (§2.4.1) goes to holders of `finance.manage` and to Owners, with the
client and the month only. The suspension proposal goes to Owners only (§5). The "monthly report conflict" alert is
critical (a possible forgery), so it also goes to Telegram (3a sends every critical alert there) with the client's name
only, and also reaches `servers.secrets` holders.

## 8. The PR split

Neutral = buildable before the owner answers. Each PR states whether it has screens; a PR with screens merges only after
the owner approves before and after screenshots.

| # | PR | Screens | Neutral? | Needs |
| --- | --- | --- | --- | --- |
| F0 | this design note; PHASES.md's Revenue row | no | yes | — |
| F1 | **`finance` app, permissions, contracts**: the four permissions, `Contract`, `ContractVersion` (append-only, trigger), `CommissionTerms` stored with no default, the fleet date mirrors, API, audit, step-up purposes, guards (no float in `finance/`, no literal rate, `finance` imports neither `features` nor the suspend service); ARCHITECTURE.md's `commercial` row, DATA_MODEL.md's `Contract`/`Subscription`/`Payment` rows and SECURITY_AND_PERMISSIONS.md §6.2's v0 money rows updated to this note | no | yes | F0 |
| F2 | **Monthly report ingest**: schema `edtech-monthly/1` and the vector, `/hooks/monthly/` (edge route, endpoint guard), `ReportSigningKey` with pending/trust/retire/revoke, `MonthlyReport`, the version rules, the `BusinessDay` check, missing and conflict alerts, `finance_verify_reports` | no | yes (the signature choice is this note's, §2.3) | F1; platform M1, M2 for real data |
| F3 | **Server cost history**: `ServerCostChange` from the cost endpoint, backfill, `ServerCostMonth` job, `FxRate` table (empty) | no | yes | F1 |
| F4 | **Payments**: record, reversal, duplicate checks (§9.3), allocation decision | no | yes | F1 |
| F5 | **Settings and invoices** (re-scoped by §11): `FinanceSettings` (the default commission terms, payment terms 14, overdue-proposal days 30), the per-client choice of terms, the commission calculators (flat, minimum-or-percent, percent, the student-band share), draft generation, adjustments, credit notes, void, gapless counters, issuing, snapshot and its hash, `finance_verify_invoices`, overdue sweep; **the Settings screen** (finance defaults) and the permission grant check | **yes** (Settings) | yes (FQ14 only decides the band model's student count; until then that model gives no line) | F1, F2, F4 |
| F6 | **Overdue alerts and the suspension proposal**, the recipient permission on alert kinds, dismissal | no | yes: N days from Settings (default 30, §11.2) | F5, 3a |
| F7 | **The client's finance page**: tabs Contract, Plan, Servers, Releases, Transactions, Invoices, Payments; record-payment and issue dialogs with step-up. Transactions = the invoice and payment lists in one dated list (Supervisor, 15 Dec 21:25) | **yes** | yes | F1–F5 |
| F8 | **Revenue dashboard** | **yes** | yes: the converted margin from a monthly rate entered by hand (FQ4 (1), §11.4) | F3, F5 |
| F9 | **Invoice delivery**: an email whose body is the invoice (§11, FQ6 (1)) | yes (a screenshot of the email) | yes | F5 |

**Platform PRs** (the platform repository's own, proposed here):

| # | PR | What |
| --- | --- | --- |
| M1 | **Monthly report generator** | builds `edtech-monthly/1` from `Order` (`PAID` by `paid_at` in the Cairo month, per day, method and currency, amounts converted to minor units with `Decimal`, never `float`), `Enrollment.source` counts, cancelled and pending counts; the shared vector; a test with no personal data in the output |
| M2 | **Report signing key and sending** | the installer generates the Ed25519 key (root 0600) and prints its fingerprint; the agent signs and sends the report after the month closes, keeps the signed file, retries hourly; the server contract updated |
| M3 | **Refunds** (only if FQ3 wants them before the platform has refunds) | a refund state on the platform, then `refunds` in the report |

Order: F1, then F2/F3/F4 in parallel, then F5, F6, F7, F8; F9 when FQ6 is answered. M1 and M2 can start with F1.

## 9. Threat model

### 9.1 A forged report

- **Without the token:** refused at the header (`401`), counted, the address blocked after 20 failures (observability
  §5.1).
- **With a stolen token, from elsewhere:** refused by the source-address rule (`403 wrong_source`, a critical alert).
- **With a stolen token and the server's address but not the signing key:** refused (`422 bad_signature`); the key is
  root-only on the server and separate from the token's file.
- **A new key pushed by an attacker:** stays `pending`; only an Owner or `servers.secrets` holder trusts it, with a
  step-up, after comparing fingerprints.
- **A changed stored report** (database access): `finance_verify_reports` fails on it; the accepted report's
  `payload_sha256` is also in the hash-chained audit log.
- **Residual: the server's root.** Whoever controls root on the client server can generate any report, signed with
  the server's own key. The daily cross-check (§2.6) catches an inconsistent generator, not a consistent lie. This is
  a contract matter (an audit right): FQ9.

### 9.2 A tampered invoice

- Issued invoices and credit notes are immutable in the service, the model and a database trigger. A void keeps the
  number; a correction is a credit note.
- `snapshot_sha256` is written into the audit chain at issue; `finance_verify_invoices` recomputes it. A database edit
  of an issued invoice is detected, and the chain (decision 16) shows when the original was issued.
- The page shows the snapshot, not live rows. A gapless counter makes a removed invoice visible as a gap.

### 9.3 A payment recorded twice

- Decision 45 (FQ13). Each check is a **warning**: the request answers `409` with the matching payment ids, and the
  person records it anyway only by confirming with a reason code (`separate_payment`, or `other` with a note). The
  code is stored on the row and audited; the amount and the reference never are. Reversed rows and reversals never
  count.
- **With a `reference`:** another row of the same client and the **same kind** (a payment or a refund) whose reference
  is the same once normalised, received at any time (no window): `409 duplicate_reference`. The method and the
  amount do not matter. Normalised = Unicode NFKC, then every whitespace removed, then casefolded (so `TRX 9ab`,
  `trx9AB` and full-width `ＴＲＸ9ab` match; `TRX-9` and `TRX9` do not). The reference is stored as typed (trimmed);
  the database no longer holds it unique (finance migration 0012).
- **Without a reference:** a payment with the same client, amount, currency and method, or a refund with any other
  refund of the client (refunds match on kind, not on amount), received within 7 days either side:
  `409 possible_duplicate`.
- An invoice is never paid more than it has open (§1.9): the rest of the payment stays unallocated on the client.
- Each record needs a step-up, and a step-up proof is single use, so a double click cannot record twice: the second
  request has no proof left (`403 step_up_required`). The duplicate checks above catch a second, separate attempt.
- Payments are never edited or deleted: a reversal names the one it cancels, so history stays complete.

### 9.4 A staff member seeing numbers without permission

- Every finance queryset is scoped with `for_user`; each answer drops the fields its reader may not see (cost and
  margin without `servers.costs`, transactions without `clients.business_metrics`). The UI hides, the server decides
  (decision 21).
- Amounts are never in the audit log, alert texts, email subjects, Telegram, logs or task arguments; finance alerts go
  to finance readers and Owners only (§7.4).
- Nothing is exported (decision 22): a guard test already fails on export code in the frontend.
- Tests: every finance endpoint read by a user holding each permission except one, checking for any amount field.

### 9.5 Currency and rounding

- **Integers in minor units, `Decimal` only for arithmetic.** Every amount column is a `BigIntegerField` of minor
  units with an ISO 4217 code; the exponent comes from a code table (most currencies 2, some 0 or 3). The report
  carries integers. A guard fails on `float(` and `FloatField` in `finance/` and on the report path.
- **A currency a person chooses is on the currencies list** in Settings, Catalogs, and not hidden (400
  `currency_not_listed`, `core.currencies`): a contract version and its terms, a payment or refund, both sides of a new
  exchange rate, and the default terms. Not any ISO code. The list takes only codes with two decimals. A row that keeps
  its currency (a next version, a corrected rate, a reversal, a credit note), a payment of a client that already deals
  in it, the next rate of a currency in the books, what the panel computes and what a platform reports are not checked
  against the list (SECURITY_AND_PERMISSIONS.md §6.2zk).
- **Round once, per line**, `ROUND_HALF_UP` to the minor unit (the accountant may ask for another rule: FQ5). Totals
  are sums of rounded lines, so an invoice always adds up.
- Basis points for rates, so `base × rate_bp / 10 000` is exact before the one rounding.
- Two currencies are never added: a sum, a margin or a comparison across currencies needs a rate (§6.3) or is refused.
- The server's existing `cost_amount` (decimal, 2 places) is converted to minor units at the boundary with the
  currency's exponent; a currency with exponent 3 is refused there until the column changes.

## 10. Owner questions (for Moataz, morning, 9 Dec)

Each is also in `QUESTIONS.md` under "For Moataz (morning, 9 Dec): FINANCE", with its options. Short form:

| # | Question | Recommendation |
| --- | --- | --- |
| FQ1 | The commission model (A percent, B flat, C tiered, D hybrid) | D: `max(minimum, gross paid orders × rate)` |
| FQ2 | The commission base: paid online orders only, or also access granted by hand (`ADMIN`) | paid orders only; the minimum covers the rest |
| FQ3 | Refunds: the month they reduce, and whether the platform should add them now | the refund's month, never below zero; platform refunds later (M3) |
| FQ4 | Currencies: the invoice currency, and how revenue and cost in different currencies are compared | invoice in the contract's currency; a monthly rate entered by hand |
| FQ5 | Invoice numbering and tax law (gapless, format, tax number, e-invoicing) | gapless per year at issue; ask the accountant before the first invoice; issuing off until then |
| FQ6 | How an invoice reaches the client under decision 22 | an email whose body is the invoice; the Teacher Panel later |
| FQ7 | Payment terms and when overdue proposes a suspension | 14 days to pay; a proposal at 30 days overdue |
| FQ8 | Who gets the finance permissions at install | Owner only; a Finance role later |
| FQ9 | An audit right in the contract against under-reporting by a server's root | yes, a clause in new contracts |
| FQ10 | Confirm three choices this note made: the minimum is pro-rated by days in a partial month (§3.2); payments are immutable from creation (a reversal row instead; DATA_MODEL said editable for 24 h); the planned `commercial` app becomes `finance`, and contracts and payments move from phase 4 to the Revenue phase | confirm all three |
| FQ11 | Finance critical alerts (report conflict) go to Telegram: decision 12's examples are technical; confirm business alerts may go there too | yes, to Owners only |
| FQ12 | Who closes a "conflicting monthly reports" alert (added 9 Dec) | answered: §11.4 |
| FQ13 | Payment duplicate checks (added 9 Dec) | answered: §11.4 |
| FQ14 | Which student count picks the band: (a) active students 30 d, total students, the higher, or a new signed report field; (b) the band edges; (c) whether Settings start with the owner's example rates (added 9 Dec, open) | (a) active students (30 days) on the month's last reported day, a signed field later; (b) each band starts at its lower number; (c) empty, entered by the Owner |

## 11. The owner's answers (Moataz, 2026-12-09, through the Supervisor)

These replace the recommendations above where they differ. Decision numbers are in docs/DECISIONS.md.

### 11.1 Commission (FQ1, FQ2; decision 41)

- **Per client, with a default.** The commission model is chosen per contract version (`CommissionTerms`, §1.1). A new
  contract version starts from the **default terms in panel Settings**. The default is copied, so a later change to
  Settings never changes a signed version. It can be edited per contract. **No number lives in code or a migration**:
  the default starts empty, and the Owner enters it on the Settings screen (FQ14 c).
- **The models offered:**
  1. **Student-band revenue share (new; the model the owner wants as the default, entered in Settings, not seeded).** The month's base (§3.2: gross paid orders from the
     accepted report) times the rate of the band the client's student count falls in. The WHOLE base is taken at that
     one rate; a band is not marginal. Bands are a list of `{from_students, rate_bp}`, at most 10, strictly increasing,
     each band starting at its lower number (FQ14 b).
     - A band whose rate is empty means "negotiated per contract". A client in that band gets no commission line until
       its contract sets a rate.
     - The owner's example: from 1 → 10 %, from 10,000 → 8 %, from 50,000 → 5 %, from 100,000 → per contract.
  2. **Flat** monthly fee (FQ1 (2)).
  3. **Minimum-or-percent**, `max(minimum, base × rate)` (FQ1 (4)).
  4. **Percent** (FQ1 (1)) stays as a special case: a minimum of zero.
  5. **Fixed amount per paid order** (owner, 24 Dec; §3.5): on one contract only, never the default.
  - Marginal tiers by amount (§3.1 C) are not offered. The `tiered` value of `CommissionTerms.model` is replaced by
    `student_band`.
- **The student count (FQ14 open):**
  - which count picks the band is the owner's answer to FQ14 a;
  - until then the count source is a Settings choice with **no default**, and a student-band contract gives no
    commission line, with the reason "student count source not chosen" (§3.3's rule);
  - the count comes from the agent's daily business report (decision 33): `students_total` or `active_30d` on the
    month's last reported day;
  - a month with no reported day gives no line, with the reason "student count missing".
- **Base:** paid online orders only (FQ2 (1)).

### 11.2 Settings (decision 41)

`FinanceSettings` (one row; `finance.manage` with step-up to change; audited with the old and new values of the
non-money fields only, and never an amount or a rate in the audit):

| Field | Default |
| --- | --- |
| default commission terms (model, bands, rate, minimum, currency) | empty |
| student count source (FQ14) | empty |
| payment terms (days) | 14 |
| overdue days before a suspension proposal | 30 |
| company name (the seller an emailed invoice names; one visible line, no mark that reorders text) | empty |
| invoice footer (one visible line, at most 300 characters, no mark that reorders text; copied at issue, §4.3) | empty |

The 14 and 30 are the owner's numbers (FQ7). A contract version may set its own payment terms. Otherwise the Settings
value at issue time is copied onto the invoice.

### 11.3 Invoices, tax and delivery (FQ5 changed 10:50, FQ6; decision 42)

- **No tax line:** Khatwa is not tax-registered. The tax line kind is removed.
- **Invoices are issued:** `INV-<year>-0001` and `CN-<year>-0001`, gapless per calendar year, numbered at issue. A void
  keeps its number.
- **Delivery:** an email whose body is the invoice, with no PDF and no attachment (FQ6 (1); F9).
- If the accountant later requires otherwise, the issuing flag switches issuing off. It is on from F5.

### 11.4 The other answers

- **FQ3:** refunds reduce the month they are made in, never below zero (§3.4). Platform refunds come later.
- **FQ4:** invoice in the contract's currency, with a monthly rate entered by hand (§6.3).
- **Reading the defaults:** `finance.view` reads Settings, including the default terms; only `finance.manage` changes them.
- **FQ8:** the finance permissions are normal grantable permissions. At install, only the Owner has them; the Owner
  grants them to anyone through the users screen. F5 adds a test that each finance permission can be granted there.
- **FQ9:** an audit-right clause in new contracts. This is contract text; nothing is built.
- **FQ10:** all three choices confirmed.
- **FQ11:** finance critical alerts (a report conflict) may go to Telegram, to the Owners' channel. F2 sends none
  today; a small follow-up PR adds it.
- **FQ12 (decision 44):** a "Resolve conflict" screen.
  - It shows both report versions side by side.
  - A `finance.manage` person picks the right one, with step-up, and the choice is audited.
  - There is no automatic close.
- **FQ13 (decision 45):** duplicates are matched by kind plus reference, with references compared ignoring case and
  spaces. Refunds match on kind, not on amount. The Supervisor's answers (2026-12-09): a repeated reference is a
  warning confirmed with a reason, not a refusal, with no time window; reversed payments never count; references are
  compared after NFKC, removing every whitespace and casefolding; without a reference, payments keep the amount rule
  and refunds match on kind only, both within 7 days. The rule is in §9.3.

