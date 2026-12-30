import type { ReactNode } from "react";

import { Mono } from "@/features/finance/expenses/bits";
import { cn } from "@/lib/utils";

import { percentOf } from "../words";
import { FILL, INK, type LineFill } from "./tones";

export interface Slice { key: string; label: string; fill: LineFill; value: number; short: string }

const RADIUS = 40; // of a ring whose length is then easy to share out by pathLength

/** The parts of a whole as a ring, with each part's amount and share beside it. */
export function Donut({ slices, children }: { slices: Slice[]; /** What stands in the middle. */ children: ReactNode }) {
  const total = slices.reduce((sum, one) => sum + one.value, 0) || 1;
  const starts = slices.map((_, index) => slices.slice(0, index).reduce((sum, one) => sum + one.value, 0) / total);
  return (
    <div className="flex flex-wrap items-center gap-x-[18px] gap-y-4 pt-1.5">
      <div className="relative size-[132px] flex-none">
        <svg viewBox="0 0 100 100" aria-hidden="true" className="size-full -rotate-90">
          {slices.map((one, index) => (
            <circle key={one.key} cx={50} cy={50} r={RADIUS} fill="none" strokeWidth={17} pathLength={100} className={INK[one.fill]}
              strokeDasharray={`${(one.value / total) * 100} 100`} strokeDashoffset={-starts[index]! * 100} />
          ))}
        </svg>
        <div className="absolute inset-0 flex flex-col items-center justify-center gap-0.5 text-center">{children}</div>
      </div>
      <ul className="m-0 flex min-w-[210px] flex-1 list-none flex-col gap-1.5 p-0">
        {slices.map((one) => (
          <li key={one.key} className="grid grid-cols-[9px_minmax(0,1fr)_62px_40px] items-center gap-x-2.5 text-[12.5px]">
            <span aria-hidden="true" className={cn("size-[9px] rounded-[3px]", FILL[one.fill])} />
            {/* the page's side, and cut at the name's own end: an English name in an Arabic page too */}
            <span className="flex min-w-0 leading-[1.7] text-t2"><span dir="auto" title={one.label} className="min-w-0 truncate">{one.label}</span></span>
            <Mono className="font-semibold text-t1">{one.short}</Mono>
            <Mono className="text-[11.5px] text-t3">{percentOf((one.value / total) * 10_000)}</Mono>
          </li>
        ))}
      </ul>
    </div>
  );
}
