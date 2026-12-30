import { QueryError } from "@/components/ui/query-error";
import { useBoardText } from "@/pages/designV2/useBoardText";

import type { CurrencyChoices } from "./currencies";

/** Under a currency field whose list could not be read: why, and "Try again". */
export function CurrenciesUnread({ from: { error, retry } }: { from: CurrencyChoices }) {
  const tx = useBoardText();
  return error ? <QueryError compact title={tx("Could not load the currencies")} error={error} retry={retry} /> : null;
}
