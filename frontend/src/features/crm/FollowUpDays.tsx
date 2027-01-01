import { Num } from "@/components/ds/Num";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useT } from "@/i18n";
import { formatDayShortIn, formatWeekdayIn } from "@/lib/datetime";
import { cn } from "@/lib/utils";
import { useBoardText, useFilledBoardText } from "@/pages/designV2/useBoardText";

import type { StripDay } from "./followUpsApi";

/** The next 7 days with their open follow-ups, today first. A day lists its own; the same day again goes back to the tabs. */
export function FollowUpDays({ days, selected, onSelect }: { days: StripDay[] | undefined; selected: string; onSelect: (day: string) => void }) {
  const tx = useBoardText();
  const fill = useFilledBoardText();
  const { language } = useT();
  return (
    <section className="flex min-w-0 flex-col gap-2 rounded-xl border border-line p-[18px] max-sm:p-4">
      <h2 id="crm-follow-up-days" className="m-0 text-[14px] font-semibold text-t1">{tx("Next 7 days")}</h2>
      <ul aria-labelledby="crm-follow-up-days" aria-busy={!days} className="-mx-2 my-0 flex list-none flex-col gap-0.5 p-0 max-xl:flex-row max-xl:overflow-x-auto">
        {!days && [0, 1, 2].map((key) => <li key={key} className="px-2 py-1"><Skeleton aria-hidden className="h-8 rounded-md" /></li>)}
        {days?.map(({ date, count, today }) => {
          const chosen = selected === date;
          const name = today ? tx("Today · section") : formatWeekdayIn(date, language);
          const day = formatDayShortIn(date, language);
          return (
            <li key={date} className="max-xl:flex-none">
              <Button type="button" variant="bare" size="bare" aria-pressed={chosen} aria-label={fill("{day}, open follow-ups: {n}", { day: `${name} ${day}`, n: count })} onClick={() => onSelect(chosen ? "" : date)}
                className={cn("flex h-9 w-full items-center justify-start gap-2 whitespace-nowrap rounded-md px-2 text-[13px] font-normal", chosen ? "bg-blue-tint text-primary-text" : "text-t2 hover:bg-soft")}>
                <span className={cn("font-medium", !chosen && "text-t1")}>{name}</span>
                <span className={cn("text-[12px]", !chosen && "text-t3")}>{day}</span>
                <span className="ms-auto"><Num className={cn("font-mono text-[12px]", !chosen && (count ? "font-semibold text-t1" : "text-t3"))}>{count}</Num></span>
              </Button>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
