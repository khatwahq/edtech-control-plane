import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

import { FILL, type Fill } from "./tones";

export interface MeterRow { key: string; label: string; /** 0 to 1 */ share: number; value: ReactNode; fill?: Fill }

/** A list of horizontal bars, one row each: the name, the bar, the value. A "long" name wraps, the others are cut. */
export function Meters({ rows, names = "short" }: { rows: MeterRow[]; names?: "short" | "client" | "long" }) {
  return (
    <ul className="m-0 flex list-none flex-col gap-1 p-0">
      {rows.map((row) => (
        <li key={row.key} className={cn("grid min-h-7 items-center gap-x-2.5 text-[12.5px]", names === "client" ? "grid-cols-[130px_minmax(0,1fr)_92px]" : names === "long" ? "grid-cols-[minmax(0,2fr)_minmax(0,1fr)_36px]" : "grid-cols-[110px_minmax(0,1fr)_92px]")}>
          <span dir="auto" className={cn("block w-fit max-w-full text-t2", names === "long" ? "leading-[1.6]" : "truncate leading-[2.1]")} title={row.label}>{row.label}</span>
          <span aria-hidden="true" className="flex h-2.5 rounded bg-soft"><span className={cn("rounded", FILL[row.fill ?? "blue"])} style={{ width: `${Math.min(1, Math.max(0, row.share)) * 100}%` }} /></span>
          <span className="whitespace-nowrap">{row.value}</span>
        </li>
      ))}
    </ul>
  );
}
