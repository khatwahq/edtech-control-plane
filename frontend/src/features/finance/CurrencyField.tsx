import { SegmentField } from "@/components/ui/form-sheet";

import { useFinanceText } from "./text";

const BASE = ["EUR", "USD", "EGP"];

/** The currency of a money form, as the Expenses board draws it: the company's three, and the client's own when it is another. */
export function CurrencyField({ value, own, onChange, error }: { value: string; /** The currency the client already uses. */ own?: string; onChange: (value: string) => void; error?: string | null }) {
  const { tx, unit } = useFinanceText();
  const codes = [...new Set([...BASE, ...(own ? [own] : []), ...(value ? [value] : [])])];
  return <SegmentField required label={tx("Currency")} value={value} onValueChange={onChange} error={error} options={codes.map((code) => ({ value: code, label: unit(code) }))} />;
}
