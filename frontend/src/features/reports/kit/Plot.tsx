import type { ReactNode } from "react";

import { Tooltip, TooltipProvider } from "@/components/ui/tooltip";
import { Mono } from "@/features/finance/expenses/bits";
import { cn } from "@/lib/utils";

import { axisTop, wholeTop, tickText } from "../words";
import { FILL, type Fill } from "./tones";

/** One series of a chart. `null`: not known, nothing is drawn. */
export interface Series { label: string; fill: Fill; values: (number | null)[] }

export function Legend({ series }: { series: Pick<Series, "label" | "fill">[] }) {
  return (
    <div className="flex flex-wrap gap-x-2 gap-y-1">
      {series.map((one) => <span key={one.label} className="inline-flex items-center gap-1.5 text-[12px] text-t2"><span aria-hidden="true" className={cn("size-[9px] rounded-[3px]", FILL[one.fill])} />{one.label}</span>)}
    </div>
  );
}

/**
 * The frame of the boards' charts: three gridlines, the scale on the start edge, and one slot per label, the first at the start (the right in
 * Arabic). `slot` draws in its own slot and `over` across all of them; a slot says its values on hover and to a screen reader.
 */
export function Plot({ labels, series, highest, height, text, top: end, said: spoken, whole = false, wide = false, slotClass, slot, over }: {
  labels: string[]; series: Series[]; highest: number; height: number; text: (value: number) => string;
  /** The end of the scale, when it is known ("out of 100"). */ top?: number;
  /** How a slot names itself, when its label is short ("20 Dec" for "20"). */ said?: string[];
  /** The values are counts: the scale then has whole numbers only. */ whole?: boolean;
  /** The names are long (a day and its month): every second one is written. */ wide?: boolean;
  slotClass?: string; slot?: (index: number, percent: (value: number) => string) => ReactNode; over?: (share: (value: number) => number) => ReactNode;
}) {
  const top = end ?? (whole ? wholeTop(highest) : axisTop(highest));
  const scaled = highest > 0 || end !== undefined; // a known end keeps its scale when every value is zero
  const ticks = scaled ? [0, 0.5, 1] : [0];
  const step = Math.ceil(labels.length / (wide ? 4 : 8)); // more than eight names, or four long ones, do not fit
  const share = (value: number) => value / top;
  const percent = (value: number) => `${share(value) * 100}%`;
  return (
    <TooltipProvider delayDuration={100}>
      {series.length > 1 && <Legend series={series} />}
      <div className="flex gap-2 pt-1.5">
        <div aria-hidden="true" className="relative w-[34px] flex-none" style={{ height }}>
          {ticks.map((tick) => <div key={tick} className="absolute inset-x-0 flex h-0 items-center" style={{ bottom: `${tick * 100}%` }}><Mono className="text-[10.5px] text-t3">{scaled ? tickText(tick * top, top) : "0"}</Mono></div>)}
        </div>
        <div className="@container flex min-w-0 flex-1 flex-col gap-2">
          <div className="relative" style={{ height }}>
            {ticks.map((tick) => <div key={tick} aria-hidden="true" className="absolute inset-x-0 h-px bg-line" style={{ bottom: `${tick * 100}%` }} />)}
            {over?.(share)}
            <div className="absolute inset-0 flex">
              {labels.map((label, index) => {
                const said = `${spoken?.[index] ?? label}: ${series.flatMap((one) => { const value = one.values[index]; return value === null || value === undefined ? [] : [`${one.label} ${text(value)}`]; }).join(" · ")}`;
                return <Tooltip key={label + index} content={said}><div role="img" aria-label={said} className={cn("flex h-full min-w-0 flex-1", slotClass)}>{slot?.(index, percent)}</div></Tooltip>;
              })}
            </div>
          </div>
          <div aria-hidden="true" className="flex">
            {/* six full month names do not fit on a phone: every second one is left out there, never the last */}
            {labels.map((label, index) => <span key={label + index} className={cn("flex min-w-0 flex-1 justify-center whitespace-nowrap text-[11.5px] text-t3", labels.length > 4 && step === 1 && (labels.length - 1 - index) % 2 === 1 && "@max-[380px]:invisible")}>{(labels.length - 1 - index) % step === 0 ? label : ""}</span>)}
          </div>
        </div>
      </div>
    </TooltipProvider>
  );
}
