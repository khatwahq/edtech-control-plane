import { cn } from "@/lib/utils";

import { Plot, type Series } from "./Plot";
import { FILL } from "./tones";

/** Columns per month, side by side or stacked. A value under zero draws nothing: the tooltip, the label and the table say it. */
export function Columns({ labels, series, stacked = false, height = 150, text, whole, wide, dense = false, said }: {
  labels: string[]; series: Series[]; stacked?: boolean; height?: number; text: (value: number) => string; whole?: boolean; wide?: boolean;
  /** Days: the columns touch. */ dense?: boolean; /** What each label stands for, in full. */ said?: string[];
}) {
  const at = (one: Series, index: number) => Math.max(0, one.values[index] ?? 0);
  const highest = Math.max(0, ...labels.map((_, index) => (stacked ? series.reduce((sum, one) => sum + at(one, index), 0) : Math.max(...series.map((one) => at(one, index))))));
  return (
    <Plot labels={labels} series={series} highest={highest} height={height} text={text} whole={whole} wide={wide} said={said} slotClass={stacked ? "flex-col-reverse items-center" : cn("items-end justify-center", !dense && "gap-[3px] px-0.5")}
      slot={(index, percent) => series.map((one) => stacked
        ? <span key={one.label} className={cn("w-full max-w-[30px] flex-none", FILL[one.fill])} style={{ height: percent(at(one, index)) }} />
        : <span key={one.label} className={cn("flex-1", dense ? "rounded-t-[2px]" : "max-w-[22px] rounded-t-[3px]", FILL[one.fill])} style={{ height: percent(at(one, index)) }} />)} />
  );
}
