import { CurrenciesUnread } from "@/features/catalogs/CurrenciesUnread";

import type { useClientCurrencies } from "./clientCurrencies";
import { useFinanceText } from "./text";

/** Under the currency of a client's contract or payment: its own currencies are still loading, or could not be read. The Settings list stays usable. */
export function ClientCurrenciesNote({ from }: { from: ReturnType<typeof useClientCurrencies> }) {
  const { tx } = useFinanceText();
  return (
    <>
      {from.loading && <p role="status" className="m-0 text-[12.5px] leading-[1.65] text-t3">{tx("Loading the client's other currencies")}</p>}
      <CurrenciesUnread title="Could not load the client's other currencies" from={from} />
    </>
  );
}
