import { useState } from "react";

import type { CurrencyChoices } from "./currencies";

/** Said on the currency field when a typed amount has no currency any more. */
export const ASK_CURRENCY = "Choose the currency of the amount you typed.";

/**
 * The currency and the exchange rate of a typed amount, for a form where something else (the vendor, the client) changes
 * what is offered. Both belong to the amount: once one is typed, the form never puts another currency under it by itself.
 * When the currency is not offered any more, it and the rate are cleared and the person picks (`asks`; saving waits). A
 * typed rate goes with any change of the currency.
 */
export function useAmountCurrency({ list, amount, automatic, starts = "", pending = false }: {
  list: CurrencyChoices;
  amount: string;
  /** What is shown until an amount is typed or a currency is picked. */
  automatic: string;
  starts?: string;
  /** More currencies are still being read: one that is not offered yet may be among them. */
  pending?: boolean;
}) {
  const [chosen, setChosen] = useState<string | null>(starts || null);
  const [typedRate, setTypedRate] = useState<{ text: string; currency: string } | null>(null);
  const typed = amount.trim() !== "";
  const unknown = Boolean(chosen) && !list.offered(chosen);
  let held = chosen;
  if (unknown && !pending) held = typed ? "" : null;
  // from the first digit on, the currency shown is the amount's own
  if (held === null && typed && !list.loading && !list.error) held = automatic;
  if (held !== chosen) setChosen(held);
  const currency = held ?? automatic;
  const rate = typedRate?.currency === currency ? typedRate.text : null;
  if (typedRate && rate === null) setTypedRate(null);
  return {
    currency,
    /** The rate as typed; null: none was, so the month's own may be used. */
    rate,
    asks: held === "",
    /** Saving waits: for a pick, or for the list that says whether the currency is offered. */
    blocked: held === "" || (unknown && pending),
    choose: setChosen,
    typeRate: (text: string) => setTypedRate({ text, currency }),
    /** Something with a currency of its own was picked: it fills the field, unless an amount is typed. */
    refill: () => { if (!typed) setChosen(null); },
  };
}
