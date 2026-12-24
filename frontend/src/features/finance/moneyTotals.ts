import type { Contract, Invoice, Payment } from "./financeApi";

/**
 * What a client has paid, from its payment rows (a client's Money tab). A payment adds, a refund takes off, and a row that
 * was reversed counts for nothing (its reversal row is the cancelling entry, so it is not counted twice). Only rows in
 * `currency` are added: two currencies are never added (`mixed` says a row in another one was left out). `complete` is
 * false when the API held back older rows (the newest 200 are sent), so a total built from them may be short.
 */
export function netPaid(rows: Payment[], currency: string, more: boolean): { minor: number; mixed: boolean; complete: boolean } {
  let minor = 0;
  let mixed = false;
  for (const row of rows) {
    if (row.currency !== currency) {
      mixed = true;
      continue;
    }
    if (row.reversed_by || row.kind === "reversal") continue;
    minor += row.kind === "refund" ? -row.amount_minor : row.amount_minor;
  }
  return { minor, mixed, complete: !more };
}

/**
 * The balance owed on the upfront contract total: the total minus what was paid, and nothing else (the owner's rule: the
 * revenue share is a separate figure). Null when it cannot be told honestly: no upfront total, a payment in another
 * currency, or payments held back.
 */
export function balanceOf(upfrontMinor: number | null, paid: { minor: number; mixed: boolean; complete: boolean }): number | null {
  if (upfrontMinor === null || paid.mixed || !paid.complete) return null;
  return upfrontMinor - paid.minor;
}

/** The overdue invoices of `currency`: how many, the sum of their totals (null if any total is hidden) and the longest delay. */
export function overdueOf(invoices: Invoice[], currency: string): { count: number; minor: number | null; days: number; mixed: boolean } {
  const rows = invoices.filter((invoice) => invoice.status === "overdue");
  const same = rows.filter((invoice) => invoice.currency === currency);
  const hidden = same.some((invoice) => invoice.total_minor === null);
  return {
    count: rows.length,
    minor: hidden ? null : same.reduce((sum, invoice) => sum + (invoice.total_minor ?? 0), 0),
    days: rows.reduce((max, invoice) => Math.max(max, invoice.days_overdue), 0),
    mixed: same.length !== rows.length,
  };
}

/**
 * The upfront contract total in `currency`: each contract's value is the `upfront_minor` of its newest version that states
 * one (a version that states none keeps the earlier value), summed over the client's contracts (ended ones too). Unknown
 * is not zero: a contract none of whose versions states a value, or whose newest version moved to another currency without
 * one, makes the total null. Nothing is derived from the monthly base fee (backend finance/hub_money.py).
 */
export function upfrontOf(contracts: Contract[], currency: string): number | null {
  let total = 0;
  let any = false;
  for (const contract of contracts) {
    const latest = contract.versions.at(-1);
    if (!latest || latest.currency !== currency) continue;
    const stated = [...contract.versions].reverse().find((version) => version.upfront_minor !== null && version.upfront_minor !== undefined);
    if (!stated || stated.currency !== latest.currency) return null;
    total += stated.upfront_minor!;
    any = true;
  }
  return any ? total : null;
}

/** How many invoices wait for money (open or overdue): the number on the client hub's Money tab. */
export function openInvoiceCount(invoices: Invoice[] | undefined): number | undefined {
  return invoices?.filter((invoice) => invoice.status === "issued" || invoice.status === "overdue").length;
}
