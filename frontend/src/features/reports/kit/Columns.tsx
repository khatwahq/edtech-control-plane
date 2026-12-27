import { Tooltip, TooltipProvider } from "@/components/ui/tooltip";
import { Mono } from "@/features/finance/expenses/bits";
import { cn } from "@/lib/utils";

import { axisTop, tickText } from "../words";
import { FILL, type Fill } from "./tones";

/** One series of a column chart. `null`: not known, nothing is drawn. `text` writes a value for the tooltip. */
export interface Series { label: string; fill: Fill; values: (number | null)[] }

export function Legend({ series }: { series: Pick<Series, "label" | "fill">[] }) {
  return (
    <div className="flex flex-wrap gap-x-2 gap-y-1">
      {series.map((one) => <span key={one.label} className="inline-flex items-center gap-1.5 text-[12px] text-t2"><span aria-hidden="true" className={cn("size-[9px] rounded-[3px]", FILL[one.fill])} />{one.label}</span>)}
    </div>
  );
}

/**
 * Columns per month, side by side or stacked, drawn as the boards do: three gridlines, the scale on the start edge, the first month at the
 * start (the right in Arabic). A value under zero draws nothing: the tooltip, the label and the table say it.
 */
export function Columns({ labels, series, stacked = false, height = 150, text, whole = false }: {
  labels: string[]; series: Series[]; stacked?: boolean; height?: number; text: (value: number) => string;
  /** The values are counts: the scale then has whole numbers only. */ whole?: boolean;
}) {
  const at = (one: Series, index: number) => Math.max(0, one.values[index] ?? 0);
  const highest = Math.max(0, ...labels.map((_, index) => (stacked ? series.reduce((sum, one) => sum + at(one, index), 0) : Math.max(...series.map((one) => at(one, index))))));
  const top = whole ? Math.max(2, 2 * Math.ceil(axisTop(highest) / 2)) : axisTop(highest);
  const ticks = highest > 0 ? [0, 0.5, 1] : [0];
  const step = Math.ceil(labels.length / 8); // more than eight names do not fit under their columns
  const percent = (value: number) => `${(value / top) * 100}%`;
  return (
    <TooltipProvider delayDuration={100}>
      <Legend series={series} />
      <div className="flex gap-2 pt-1.5">
        <div aria-hidden="true" className="relative w-[34px] flex-none" style={{ height }}>
          {ticks.map((tick) => <div key={tick} className="absolute inset-x-0 flex h-0 items-center" style={{ bottom: `${tick * 100}%` }}><Mono className="text-[10.5px] text-t3">{highest > 0 ? tickText(tick * top, top) : "0"}</Mono></div>)}
        </div>
        <div className="@container flex min-w-0 flex-1 flex-col gap-2">
          <div className="relative" style={{ height }}>
            {ticks.map((tick) => <div key={tick} aria-hidden="true" className="absolute inset-x-0 h-px bg-line" style={{ bottom: `${tick * 100}%` }} />)}
            <div className="absolute inset-0 flex">
              {labels.map((label, index) => {
                const said = `${label}: ${series.flatMap((one) => { const value = one.values[index]; return value === null || value === undefined ? [] : [`${one.label} ${text(value)}`]; }).join(" · ")}`;
                return (
                  <Tooltip key={label + index} content={said}>
                    <div role="img" aria-label={said} className={cn("flex h-full min-w-0 flex-1", stacked ? "flex-col-reverse items-center" : "items-end justify-center gap-[3px]")}>
                      {series.map((one) => stacked
                        ? <span key={one.label} className={cn("w-full max-w-[30px] flex-none", FILL[one.fill])} style={{ height: percent(at(one, index)) }} />
                        : <span key={one.label} className={cn("max-w-[22px] flex-1 rounded-t-[3px]", FILL[one.fill])} style={{ height: percent(at(one, index)) }} />)}
                    </div>
                  </Tooltip>
                );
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
