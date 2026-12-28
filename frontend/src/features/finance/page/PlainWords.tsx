import { cn } from "@/lib/utils";

import type { Invoice } from "../financeApi";
import { useFinanceText } from "../text";

/** What an invoice is and what a payment is, on the pages and sheets of payments: people mix the two up. */
export function InvoiceOrPayment({ className }: { className?: string }) {
  const { tx } = useFinanceText();
  return (
    <p className={cn("m-0 text-[13px] leading-[1.65] text-t2", className)}>
      {tx("An invoice is what the client has to pay. A payment is money that has arrived. Link the payment to its invoice to know how much the client still owes.")}
    </p>
  );
}

/** "Paid X of Y · Z left" under an issued invoice's client; nothing for a draft, a void one, or an amount this role may not see. */
export function PaidOf({ invoice }: { invoice: Invoice }) {
  const { tx, money } = useFinanceText();
  const { total_minor: total, paid_minor: paid, open_minor: open, currency } = invoice;
  if (invoice.status === "draft" || invoice.status === "void" || total == null || paid == null || open == null) return null;
  return <span className="text-[12px] leading-[1.5] text-t3">{tx("Paid {paid} of {total} · {left} left", { paid: money(paid, currency), total: money(total, currency), left: money(open, currency) })}</span>;
}
