import { StatusBadge } from "@/components/ui/status-badge";

import type { Invoice } from "../financeApi";
import { useFinanceText } from "../text";
import { invoiceWord } from "./invoiceState";

export function InvoiceStateBadge({ invoice, className }: { invoice: Invoice; className?: string }) {
  const { tx } = useFinanceText();
  const [tone, word] = invoiceWord(invoice);
  return <StatusBadge dot tone={tone} className={className}>{tx(word)}</StatusBadge>;
}
