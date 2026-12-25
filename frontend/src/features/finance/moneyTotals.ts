import type { Contract, Invoice, Payment } from "./financeApi";
import { late, owing } from "./page/invoiceState";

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

/** The overdue invoices of `currency`: how many, the sum of what is still open on them (null if any is hidden) and the longest delay. */
export function overdueOf(invoices: Invoice[], currency: string): { count: number; minor: number | null; days: number; mixed: boolean } {
  const rows = invoices.filter(late);
  const open = (invoice: Invoice) => (invoice.open_minor === undefined ? invoice.total_minor : invoice.open_minor);
  const same = rows.filter((invoice) => invoice.currency === currency);
  const hidden = same.some((invoice) => open(invoice) === null);
  return {
    count: rows.length,
    minor: hidden ? null : same.reduce((sum, invoice) => sum + (open(invoice) ?? 0), 0),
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
  return invoices?.filter(owing).length;
}
