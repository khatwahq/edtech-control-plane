import { TriangleAlert } from "lucide-react";

import { useT } from "@/i18n";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import type { Left } from "../reportsApi";
import { leftOut, moneyText } from "../words";

/** What the pounds of a page do not count, because it has no exchange rate. Nothing when all is counted. */
export function LeftOut({ lists }: { lists: Left[][] }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const left = leftOut(lists);
  if (left.length === 0) return null;
  return (
    <div role="status" className="flex items-start gap-2.5 rounded-lg bg-warn-tint px-3.5 py-3 text-meta leading-[1.65] text-warn-text">
      <TriangleAlert aria-hidden="true" strokeWidth={1.75} className="mt-[3px] size-3.5 shrink-0" />
      <span>{fill("Not counted here, because there is no exchange rate:")} {left.map((one) => moneyText(one.amount_minor, language, one.currency)).join(" · ")}</span>
    </div>
  );
}
