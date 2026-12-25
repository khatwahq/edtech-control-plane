import type { BadgeTone } from "@/components/ui/status-badge";

import type { Invoice } from "../financeApi";

/** Whether money is still owed on it: issued, and not paid or credited in full. */
export const owing = (invoice: Invoice) => (invoice.status === "issued" || invoice.status === "overdue") && invoice.settlement !== "paid" && invoice.settlement !== "credited";
export const late = (invoice: Invoice) => owing(invoice) && (invoice.days_overdue > 0 || invoice.status === "overdue");

/** The one word of an invoice: what was paid comes first, since an invoice paid late keeps the stored status `overdue`. */
export function invoiceWord(invoice: Invoice): [BadgeTone, string] {
  if (invoice.status === "draft") return ["neutral", "Draft"];
  if (invoice.status === "void") return ["neutral", "Void"];
  if (invoice.settlement === "paid") return ["ok", "Paid · state"];
  if (invoice.settlement === "credited") return ["neutral", "Credited"];
  if (late(invoice)) return ["bad", "Overdue · state"];
  return invoice.settlement === "partly_paid" ? ["warn", "Partly paid"] : ["blue", "Issued · state"];
}
