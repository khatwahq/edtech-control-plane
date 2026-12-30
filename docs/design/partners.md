# Partners: contributions, loans and the profit split (status: records built 2026-12-24; distribution not built)

A partner may put money into the company (a contribution) or lend it (a loan), any amount, in any currency. The panel
records it, and keeps each partner's default profit share with its start day. Computing and paying a distribution is
**not built**; §4 fixes the rules it will follow, so that nothing recorded now has to change for it.

The real names and shares are data, typed in the panel by the owner. None is in the code, the tests or the docs.

## 1. What these records are not

A contribution, a loan and a repayment are **never revenue, never an expense and never a payment**:

- they live in their own tables (`expenses.Partner`, `PartnerShare`, `PartnerEntry`), and no report, dashboard or
  export reads them. `tests/expenses/test_partners.py` fails when another module starts to;
- a loan does not raise a profit and its repayment does not lower one. The same holds for a contribution;
- `Payment` stays what a client paid, and `Expense` what the company spent. Interest on a loan, if there ever is any,
  would be an expense of its own.

They are in the `expenses` app and not in a new one: they use its text, currency and amount checks and its append-only
base, and the import rules already keep `fleet` and `finance` from importing it. A new app would have needed the same
rules and a second copy of those helpers.

## 2. The records

| Record | Rules |
| --- | --- |
| `Partner` | a name (once, whatever its case), an active flag, a version. A text with 6 or more digits is refused: never a bank or card number. Not switched off while holding a share above zero today or later (409 `partner_has_share`) |
| `PartnerShare` | append-only: partner, basis points (0 to 10,000), start day. In force on a day: each partner's row with the latest start up to that day; of two with the same start, the one recorded last. Zero ends a share |
| `PartnerEntry` | append-only: partner, `contribution` / `loan` / `loan_repayment`, a day up to today (Cairo), minor units above zero, currency, note. A mistake is undone by a reversal: once, with a reason, on the original's day |

**Shares are usable only when they add up to exactly 10,000** on the day asked. Any total can be stored (partners may
be entered one at a time); the read then says `usable: false` with `shares_not_complete`, or `no_shares`. A
distribution must refuse to run on shares that are not usable, never scale them.

**A repayment never exceeds the loans.** Per partner and currency, loans less repayments stay at zero or above on
every day, reversals included. So a repayment dated before its loan is refused (409 `repayment_exceeds_loans`), and a
loan that was repaid cannot be reversed before its repayment is (409 `loan_already_repaid`). Both are checked under a
lock on the partner's row. A partner who is switched off can still be repaid, and nothing else.

**Currencies are never added.** A balance is per partner and per currency: contributed, lent, repaid, outstanding.

## 3. A contract with its own split (later)

Some older contracts have their own split. A `PartnerShare` row is always a **default**. A per-contract rule is added
as a nullable `contract` column (null: the default) or as a table of its own; either way no stored row changes. A
contract's own split replaces the default for that contract's result as a whole, needs the same exact total, and the
defaults keep applying to everything else.

## 4. Distribution (later): losses carry forward

The rules for the work that computes a distribution:

1. **A loss is shown as a negative number**, never as zero, an empty cell or a missing month.
2. **The basis is the cumulative balance**, not the month: every month's result so far, less what was already
   distributed. A losing month therefore carries forward by itself.
3. **No payout while the cumulative balance is zero or below.** A profitable month first covers earlier losses, and
   only what is above zero can be distributed.
4. A contribution or a loan **does not cover a loss** in this computation: it brings cash, not profit. A repayment of
   a loan is not a distribution, and is owed whether or not there is a profit.
5. One balance per currency. Nothing is converted without a rule from the owner.
6. A distribution stores the shares it used. A share recorded later with an earlier start day must not rewrite a past
   distribution.

An example with made-up amounts, in one currency:

| Month | Result | Cumulative | Can be distributed |
| --- | --- | --- | --- |
| 1 | -300 | -300 | 0 |
| 2 | 200 | -100 | 0 |
| 3 | 250 | 150 | 150 |

**For the owner, before it is built:** the first month that counts; how currencies are treated; how a loss inside a
contract with its own split is carried (alone, or with the rest); and whether loans are repaid before profit is
distributed.

## 5. Permissions and audit

`finance.partners.view` and `finance.partners.manage` (dangerous; step-up `finance.partners`), Owners only at install.
SECURITY_AND_PERMISSIONS.md §6.2zi has the endpoints and checks. The audit holds ids, kinds, days and field names,
never a name, a share, an amount or a note.
