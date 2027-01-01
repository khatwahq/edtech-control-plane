import { Fragment } from "react";

import { Tooltip, TooltipProvider } from "@/components/ui/tooltip";
import { useT } from "@/i18n";
import { formatWeekdayIn } from "@/lib/datetime";
import { cn } from "@/lib/utils";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { CardNote, ReportCard } from "../kit/ReportCard";
import { ReportTable } from "../kit/ReportTable";
import type { CrmActivityReport } from "../reportsApi";
import { counted, percentOf } from "../words";
import { dayOfWeekday, hourText, WEEK_ORDER } from "./words";

const CALLS: Parameters<typeof counted>[2] = { en: ["call", "calls"], ar: ["مكالمة واحدة", "مكالمتين", "مكالمات", "مكالمة"] };

/** Five strengths of blue, the weakest share to the strongest. Each keeps its own ink readable, in both themes. */
const STRENGTH = [
  "bg-[color-mix(in_srgb,var(--color-primary)_12%,var(--color-surface))] text-t1",
  "bg-[color-mix(in_srgb,var(--color-primary)_24%,var(--color-surface))] text-t1",
  "bg-[color-mix(in_srgb,var(--color-primary)_36%,var(--color-surface))] text-t1",
  "bg-[color-mix(in_srgb,var(--color-primary)_48%,var(--color-surface))] text-t1",
  "bg-primary font-semibold text-primary-foreground",
];

/** The share of calls that reached the lead, by weekday and two hours. A time with too few calls has no share. */
export function CallTimesCard({ report }: { report: CrmActivityReport }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const title = fill("When is the best time to call?");
  const { best, min_calls, rows, slot_hours } = report.call_times;
  const known = rows.flatMap((row) => (row.answered_bp === null ? [] : [row.answered_bp]));
  const few = fill("A time needs {n} calls or more before its share means something.", { n: min_calls });
  if (!best || known.length === 0) return <ReportCard title={title} chart={<CardNote>{fill("Too few calls to say.")} {few}</CardNote>} />;
  const [low, high] = [Math.min(...known), Math.max(...known)];
  const days = WEEK_ORDER.filter((day) => rows.some((row) => row.weekday === day));
  const [from, to] = [Math.min(...rows.map((row) => row.hour)), Math.max(...rows.map((row) => row.hour))];
  const hours = Array.from({ length: (to - from) / slot_hours + 1 }, (_, index) => from + index * slot_hours);
  const at = (weekday: number, hour: number) => rows.find((row) => row.weekday === weekday && row.hour === hour);
  const dayName = (weekday: number) => formatWeekdayIn(dayOfWeekday(weekday), language);
  const strength = (bp: number) => STRENGTH[high === low ? 4 : Math.round(((bp - low) / (high - low)) * 4)];
  const partial = rows.some((row) => row.answered_bp === null) || rows.length < days.length * hours.length;
  return (
    <ReportCard title={title} sub={known.length === 1 ? fill("Only one time has enough calls, so there is nothing to compare it with.") : fill("{day}, from {hour}: {p} answer.", { day: dayName(best.weekday), hour: hourText(best.hour, language), p: percentOf(best.answered_bp ?? 0) })} foot={partial ? few : undefined}
      chart={(
        <TooltipProvider delayDuration={100}>
          <div className="relative overflow-x-auto">
            <div className="grid items-center gap-1" style={{ gridTemplateColumns: `80px repeat(${hours.length}, minmax(0, 1fr))`, minWidth: 80 + hours.length * 46 }}>
              <span />{hours.map((hour) => <span key={hour} aria-hidden="true" className="text-center text-[11.5px] text-t3">{hourText(hour, language)}</span>)}
              {days.map((day) => (
                <Fragment key={day}>
                  <span className="text-[12.5px] text-t2">{dayName(day)}</span>
                  {hours.map((hour) => {
                    const one = at(day, hour);
                    const bp = one?.answered_bp ?? null;
                    const said = `${dayName(day)}, ${hourText(hour, language)}: ${bp !== null ? fill("{p} of {calls} answered", { p: percentOf(bp), calls: counted(one!.calls, language, CALLS) }) : one ? fill("{calls}, too few to say", { calls: counted(one.calls, language, CALLS) }) : fill("no call")}`;
                    return <Tooltip key={hour} content={said}><span role="img" aria-label={said} className={cn("flex h-6 items-center justify-center rounded text-[11px]", bp === null ? "border border-dashed border-line-panel" : strength(bp))}>{bp !== null && <bdi dir="ltr" className="font-mono">{percentOf(bp)}</bdi>}</span></Tooltip>;
                  })}
                </Fragment>
              ))}
            </div>
          </div>
        </TooltipProvider>
      )}
      table={<ReportTable label={title} min={80 + hours.length * 56} columns={[{ key: "day", head: fill("Day") }, ...hours.map((hour) => ({ key: String(hour), head: hourText(hour, language) }))]}
        rows={days.map((day) => ({ key: String(day), cells: [dayName(day), ...hours.map((hour) => { const bp = at(day, hour)?.answered_bp ?? null; return <span key={hour} className="font-mono">{bp === null ? "—" : percentOf(bp)}</span>; })] }))} />} />
  );
}
