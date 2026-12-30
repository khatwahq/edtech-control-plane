import { useState } from "react";

import { CurrenciesUnread } from "@/features/catalogs/CurrenciesUnread";
import { useCurrencies } from "@/features/catalogs/currencies";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { LabeledSelect } from "./select-field";

/**
 * A currency picked from the list in Settings, never typed. `own`: what the record, or the client the money is from,
 * already uses; it stays offered when the list hides it, also after another one is picked. Left out, it is the value the
 * field opened with; a new record passes none (""). `none` is the empty choice's words.
 */
export function CurrencySelect({ value, own, onValueChange, label, hint, error, required, none }: {
  value: string; own?: string | readonly string[]; onValueChange: (code: string) => void; label: string; hint?: string; error?: string | null; required?: boolean; none?: string;
}) {
  const tx = useBoardText();
  const [opened] = useState(value);
  const list = useCurrencies(...[own ?? opened].flat(), value);
  return (
    <div className="flex min-w-0 flex-col gap-1.5">
      <LabeledSelect label={label} hint={hint} error={error} required={required} value={value} onValueChange={onValueChange}
        options={[...(required && value ? [] : [{ value: "", label: list.loading ? tx("Loading") : none ?? tx("Choose"), disabled: required }]), ...list.options]} />
      <CurrenciesUnread from={list} />
    </div>
  );
}
