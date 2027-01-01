import { useT } from "@/i18n";
import { cn } from "@/lib/utils";

import { Plot, type Series } from "./Plot";
import { FILL, INK, type LineFill } from "./tones";

/** Lines over time, from zero. A point that is not known breaks its line. The first point is at the start: the right in Arabic. */
export function Lines({ labels, series, height = 150, text, top, whole, wide }: { labels: string[]; series: (Series & { fill: LineFill })[]; height?: number; text: (value: number) => string; top?: number; whole?: boolean; wide?: boolean }) {
  const { dir } = useT();
  const highest = Math.max(0, ...series.flatMap((one) => one.values.map((value) => value ?? 0)));
  const at = (index: number) => ((index + 0.5) / labels.length) * 100;
  return (
    <Plot labels={labels} series={series} highest={highest} height={height} text={text} top={top} whole={whole} wide={wide} over={(share) => (
      <div aria-hidden="true" className="absolute inset-0">
        <svg viewBox="0 0 100 100" preserveAspectRatio="none" className="absolute inset-0 size-full overflow-visible">
          {series.map((one) => {
            const path = one.values.map((value, index) => (value === null ? "" : `${index > 0 && one.values[index - 1] !== null ? "L" : "M"}${dir === "rtl" ? 100 - at(index) : at(index)} ${100 - share(value) * 100}`)).join("");
            return <path key={one.label} d={path} fill="none" strokeWidth={2} strokeLinejoin="round" vectorEffect="non-scaling-stroke" className={INK[one.fill]} />;
          })}
        </svg>
        {series.flatMap((one) => one.values.map((value, index) => value !== null && <span key={one.label + index} className={cn("absolute -mb-[3px] -ms-[3px] size-1.5 rounded-full", FILL[one.fill])} style={{ insetInlineStart: `${at(index)}%`, bottom: `${share(value) * 100}%` }} />))}
      </div>
    )} />
  );
}
