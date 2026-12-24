import type { Invoice, Payment } from "./financeApi";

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
 * The revenue share of the newest invoice that has a commission line (not a void one): its month, number and the sum of its
 * commission lines. `hidden`: the reader lacks clients.business_metrics, so the amount is null and never computed.
 */
export function revenueShareOf(invoices: Invoice[]): { invoice: Invoice; minor: number | null } | null {
  const withLine = invoices
    .filter((invoice) => invoice.status !== "void" && invoice.lines.some((line) => line.kind === "commission"))
    .sort((a, b) => b.period.localeCompare(a.period));
  const invoice = withLine[0];
  if (!invoice) return null;
  const lines = invoice.lines.filter((line) => line.kind === "commission");
  return { invoice, minor: lines.some((line) => line.amount_minor === null) ? null : lines.reduce((sum, line) => sum + (line.amount_minor ?? 0), 0) };
}
