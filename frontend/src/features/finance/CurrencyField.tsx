import { LabeledSelect } from "@/components/ui/select-field";
import { CurrenciesUnread } from "@/features/catalogs/CurrenciesUnread";
import { useCurrencies } from "@/features/catalogs/currencies";

import { useFinanceText } from "./text";

/**
 * The currency of a money form: picked from the company's list in Settings, never typed. `own`: what the record had
 * when the form opened, or what the client the money is from already uses; it stays offered, marked, when the list hides
 * it. `none`: the words of the empty choice.
 */
export function CurrencyField({ value, own = [], onChange, error, label, hint, none, without, required = true }: {
  value: string; own?: string | readonly string[]; onChange: (value: string) => void; error?: string | null; label?: string; hint?: string; none?: string; /** A currency this field never takes. */ without?: string; required?: boolean;
}) {
  const { tx } = useFinanceText();
  const list = useCurrencies(...[own].flat(), value);
  // the empty choice: a prompt until one is picked, or a choice of its own where the field may stay empty
  const empty = required && value ? [] : [{ value: "", label: list.loading ? tx("Loading") : none ?? tx("Choose"), disabled: required }];
  return (
    <div className="flex min-w-0 flex-col gap-1.5">
      <LabeledSelect label={label ?? tx("Currency")} hint={hint} error={error} required={required} value={value} onValueChange={onChange} options={[...empty, ...list.options.filter((option) => option.value !== without)]} />
      <CurrenciesUnread from={list} />
    </div>
  );
}
