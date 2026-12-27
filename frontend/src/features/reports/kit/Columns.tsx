import { cn } from "@/lib/utils";

import { Plot, type Series } from "./Plot";
import { FILL } from "./tones";

/** Columns per month, side by side or stacked. A value under zero draws nothing: the tooltip, the label and the table say it. */
export function Columns({ labels, series, stacked = false, height = 150, text, whole }: {
  labels: string[]; series: Series[]; stacked?: boolean; height?: number; text: (value: number) => string; whole?: boolean;
}) {
  const at = (one: Series, index: number) => Math.max(0, one.values[index] ?? 0);
  const highest = Math.max(0, ...labels.map((_, index) => (stacked ? series.reduce((sum, one) => sum + at(one, index), 0) : Math.max(...series.map((one) => at(one, index))))));
  return (
    <Plot labels={labels} series={series} highest={highest} height={height} text={text} whole={whole} slotClass={stacked ? "flex-col-reverse items-center" : "items-end justify-center gap-[3px] px-0.5"}
      slot={(index, percent) => series.map((one) => stacked
        ? <span key={one.label} className={cn("w-full max-w-[30px] flex-none", FILL[one.fill])} style={{ height: percent(at(one, index)) }} />
        : <span key={one.label} className={cn("max-w-[22px] flex-1 rounded-t-[3px]", FILL[one.fill])} style={{ height: percent(at(one, index)) }} />)} />
  );
}
