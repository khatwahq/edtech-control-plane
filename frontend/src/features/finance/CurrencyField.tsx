import { LabeledSelect } from "@/components/ui/select-field";
import { ASK_CURRENCY } from "@/features/catalogs/amountCurrency";
import { CurrenciesUnread } from "@/features/catalogs/CurrenciesUnread";
import { useCurrencies } from "@/features/catalogs/currencies";
import { ManageListLink } from "@/features/lists/ManageListLink";

import { useFinanceText } from "./text";

/**
 * The currency of a money form: picked from the company's list in Settings, never typed. `own`: what the server takes
 * for this record beside that list (its currency now, what its client deals in); offered, marked, when the list hides
 * it. A value that is offered no more reads as not chosen, and the field asks again. `none`: the words of the empty
 * choice. `pending`: more of `own` is still being read, so the value stands until then.
 */
export function CurrencyField({ value, own = [], onChange, error, label, hint, none, pending, required = true }: {
  value: string; own?: string | readonly string[]; onChange: (value: string) => void; error?: string | null; label?: string; hint?: string; none?: string; pending?: boolean; required?: boolean;
}) {
  const { tx } = useFinanceText();
  const list = useCurrencies(...[own].flat(), pending ? value : "");
  const lost = value !== "" && !list.offered(value);
  // the empty choice: a prompt until one is picked, or a choice of its own where the field may stay empty
  const empty = lost ? [{ value, label: tx("Choose"), disabled: true }] : required && value ? [] : [{ value: "", label: list.loading ? tx("Loading") : none ?? tx("Choose"), disabled: required }];
  return (
    <div className="flex min-w-0 flex-col gap-1.5">
      <LabeledSelect label={label ?? tx("Currency")} manage={<ManageListLink list="currencies" />} hint={hint} error={lost ? tx(ASK_CURRENCY) : error} required={required} value={value} onValueChange={onChange} options={[...empty, ...list.options]} />
      <CurrenciesUnread from={list} />
    </div>
  );
}
