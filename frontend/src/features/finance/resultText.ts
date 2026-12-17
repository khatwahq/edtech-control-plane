import type { MessageKey } from "@/i18n";

import type { ApplyResult } from "./financeApi";
import { formatMinor } from "./format";

type Translate = (key: MessageKey, params?: Record<string, string | number>) => string;

/**
 * What recording, applying or undoing a payment did, in one plain sentence (the owner's wording): "Paid INV-0012 in
 * full; EGP 1,200.00 left on INV-0013". Every number is the API's, never computed here.
 */
export function resultText(t: Translate, result: ApplyResult): string {
  const money = (minor: number | null | undefined) => formatMinor(minor ?? 0, result.currency);
  switch (result.outcome) {
    case "applied": {
      const parts = result.invoices.map((invoice, index) => {
        const left = invoice.left_minor ?? 0;
        if (left === 0) return t("payments.result.paidFull", { number: invoice.number });
        if (index === 0) return t("payments.result.partOnly", { paid: money(invoice.amount_minor), number: invoice.number, left: money(left) });
        return t("payments.result.left", { left: money(left), number: invoice.number });
      });
      if ((result.credit_minor ?? 0) > 0) parts.push(t("payments.result.credit", { amount: money(result.credit_minor) }));
      return `${parts.join(t("payments.result.join"))}.`;
    }
    case "undone":
      return result.invoices.length
        ? t("payments.result.undone", { list: result.invoices.map((invoice) => invoice.number).join(t("payments.list.separator")), amount: money(result.credit_minor) })
        : t("payments.result.undoneCredit", { amount: money(result.credit_minor) });
    case "no_open_invoice":
      return t("payments.result.noOpenInvoice", { amount: money(result.credit_minor) });
    case "kept":
      return t("payments.result.kept", { amount: money(result.credit_minor) });
    case "no_invoice_access":
      return t("payments.result.noAccess", { amount: money(result.credit_minor) });
    case "commission_hidden":
      return t("payments.result.hidden", { amount: money(result.credit_minor) });
  }
}
