import { LabeledSelect } from "@/components/ui/select-field";
import { currencyLabel, useCurrencies } from "@/features/catalogs/currencies";
import { ManageListLink } from "@/features/lists/ManageListLink";
import { useT } from "@/i18n";

import { useFinanceText } from "./text";

/** The currency of a money form: the company's list in Settings, and the client's own when it is not in it. */
export function CurrencyField({ value, own, onChange, error }: { value: string; /** The currency the client already uses. */ own?: string; onChange: (value: string) => void; error?: string | null }) {
  const { tx } = useFinanceText();
  const { language } = useT();
  const { codes } = useCurrencies(own, value);
  return <LabeledSelect required label={tx("Currency")} manage={<ManageListLink list="currencies" />} value={value} onValueChange={onChange} error={error} options={codes.map((code) => ({ value: code, label: currencyLabel(code, language) }))} />;
}
