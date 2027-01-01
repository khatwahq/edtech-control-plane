import { decimalMinor } from "@/features/finance/format";
import { useFinanceText } from "@/features/finance/text";

import { money } from "./format";

/**
 * A server's cost as the finance pages write amounts: "EUR 26.99", and in Arabic "26.99 يورو". An amount finer than its
 * currency's smallest unit (a yearly price split in months) is not one of theirs: it is shown as the server sent it.
 */
export function useCostText(): (amount: string, currency: string) => string {
  const text = useFinanceText();
  return (amount, currency) => {
    const minor = decimalMinor(amount, currency);
    return minor === null ? money(amount, currency) : text.money(minor, currency);
  };
}
