import { cn } from "@/lib/utils";

import { amountDigits } from "../expenses/expenseMath";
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

/** "Paid X of Y · Z left", with what a credit note took off when there is one, under an issued invoice's client; nothing for a draft, a void one, or an amount this role may not see. */
export function PaidOf({ invoice }: { invoice: Invoice }) {
  const { tx } = useFinanceText();
  const { total_minor: total, paid_minor: paid, open_minor: open, currency } = invoice;
  if (invoice.status === "draft" || invoice.status === "void" || total == null || paid == null || open == null) return null;
  const credited = total - paid - open + (invoice.overpaid_minor ?? 0); // backend settlement.py: open - overpaid = total - credited - paid
  // the row names the currency beside its amount
  const bare = (minor: number) => amountDigits(minor, currency, true);
  return <span className="text-[12px] leading-[1.5] text-t3">{credited > 0
    ? tx("Paid {paid} of {total} · {credited} taken off · {left} left", { paid: bare(paid), total: bare(total), credited: bare(credited), left: bare(open) })
    : tx("Paid {paid} of {total} · {left} left", { paid: bare(paid), total: bare(total), left: bare(open) })}</span>;
}
