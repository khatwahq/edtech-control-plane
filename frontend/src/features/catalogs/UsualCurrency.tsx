import { useT } from "@/i18n";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { currencyLabel } from "./currencies";

/** Under the currency of a typed amount: the picked vendor usually bills in another one. It only says so; nothing changes by itself. */
export function UsualCurrency({ usual, amount, currency }: { usual?: string | null; amount: string; currency: string }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  if (!usual || !currency || usual === currency || !amount.trim()) return null;
  return <p role="status" className="m-0 text-[12.5px] leading-[1.5] text-t3">{fill("This vendor usually bills in {currency}.", { currency: currencyLabel(usual, language) })}</p>;
}
