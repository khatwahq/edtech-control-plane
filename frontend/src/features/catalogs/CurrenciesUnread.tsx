import { QueryError } from "@/components/ui/query-error";
import { useBoardText } from "@/pages/designV2/useBoardText";

import type { CurrencyChoices } from "./currencies";

/** Under a currency field whose list, or whose client's own currencies, could not be read: why, and "Try again". */
export function CurrenciesUnread({ from: { error, retry }, title = "Could not load the currencies" }: { from: Pick<CurrencyChoices, "error" | "retry">; title?: string }) {
  const tx = useBoardText();
  return error ? <QueryError compact title={tx(title)} error={error} retry={retry} /> : null;
}
