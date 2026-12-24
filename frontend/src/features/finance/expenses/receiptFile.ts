import type { Vendor } from "./expensesApi";

/** What the API takes (backend expenses/receipts.py): four types, 5 MB. */
export const RECEIPT_ACCEPT = "application/pdf,image/png,image/jpeg,image/webp,.pdf,.png,.jpg,.jpeg,.webp";
const MAX_BYTES = 5 * 1024 * 1024;

/** Why this file cannot be a receipt, before it is sent; null when it looks right. The API decides, by the bytes. */
export function receiptProblem(file: File): string | null {
  if (!/\.(pdf|png|jpe?g|webp)$/i.test(file.name)) return "Use a PDF, PNG, JPG or WebP file.";
  if (file.size === 0) return "This file is empty.";
  return file.size > MAX_BYTES ? "This file is too big. A receipt can be up to 5 MB." : null;
}

export function fileSize(bytes: number): string {
  return bytes < 1024 * 1024 ? `${Math.max(1, Math.round(bytes / 1024))} KB` : `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

const iso = (year: number, month: number, day: number) => {
  const last = new Date(Date.UTC(year, month, 0)).getUTCDate();
  return new Date(Date.UTC(year, month - 1, Math.min(day, last))).toISOString().slice(0, 10);
};

/**
 * The vendor's next due date once an expense of `spentOn` is recorded: that is what the panel reminds about, never the
 * expense's own "It repeats". An expense counts for a due date from 14 days before it (60 for a yearly bill), as in
 * backend expenses/billing.py. Null when the vendor has no due date.
 */
export function dueAfter(vendor: Vendor, spentOn: string): string | null {
  const due = vendor.next_due;
  if (!due || !vendor.due_day) return null;
  const yearly = vendor.billing === "yearly";
  const start = new Date(Date.parse(`${due}T00:00:00Z`) - (yearly ? 60 : 14) * 86_400_000).toISOString().slice(0, 10);
  if (spentOn < start) return due;
  const year = Number(due.slice(0, 4));
  const month = Number(due.slice(5, 7));
  if (yearly) return iso(year + 1, month, vendor.due_day);
  return month === 12 ? iso(year + 1, 1, vendor.due_day) : iso(year, month + 1, vendor.due_day);
}
