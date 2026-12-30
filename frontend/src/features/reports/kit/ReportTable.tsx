import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

export interface Column { key: string; head: ReactNode }
export interface TableRow { key: string; cells: ReactNode[]; strong?: boolean; tone?: "bad" | "soft" }

/**
 * A table of a report. Every heading and every value starts at its column's start edge, numbers too (the owner's rule for all tables).
 * `cols` is the grid of the columns; `min` lets a wide one scroll in its own box; `tall` is for rows with a sentence in them.
 * On a phone nothing scrolls: each row is a card, the first value across it and the others two in a line, each under its column's name.
 */
// The same card, width and names as the server status tables on a phone (features/status/parts.tsx, PHONE_CARDS: #415), here for a table of divs.
// The `!` is over the columns and the least width, which are inline.
const PHONE_ROW = "max-[760px]:grid-cols-2! max-[760px]:items-start max-[760px]:gap-x-4! max-[760px]:gap-y-3 max-[760px]:p-4";
const PHONE_CELL = "max-[760px]:wrap-anywhere max-[760px]:first:col-span-2 max-[760px]:[&:last-child:nth-child(even)]:col-span-2 max-[760px]:empty:hidden " +
  "max-[760px]:data-label:before:mb-0.5 max-[760px]:data-label:before:block max-[760px]:data-label:before:font-sans max-[760px]:data-label:before:text-[12px] max-[760px]:data-label:before:font-normal max-[760px]:data-label:before:text-t3 max-[760px]:data-label:before:content-[attr(data-label)]";

export function ReportTable({ label, columns, rows, cols, min, tall, gap = 12 }: { label: string; columns: Column[]; rows: TableRow[]; cols?: string; min?: number; tall?: boolean; gap?: number }) {
  const grid = { gridTemplateColumns: cols ?? `repeat(${columns.length}, minmax(0, 1fr))`, columnGap: gap };
  return (
    <div className="relative min-w-0 overflow-x-auto">
      <div role="table" aria-label={label} className="max-[760px]:min-w-0!" style={min ? { minWidth: min } : undefined}>
        <div role="row" className="grid items-end border-b border-line-panel px-2.5 py-2 max-[760px]:sr-only" style={grid}>
          {columns.map((column) => <div key={column.key} role="columnheader" className="min-w-0 text-start text-[12px] font-semibold leading-[1.5] text-t3">{column.head}</div>)}
        </div>
        {rows.map((row) => (
          <div key={row.key} role="row" className={cn("grid items-center border-b border-line px-2.5 py-0.5 text-[13px]", tall ? "min-h-[52px]" : "min-h-8", row.strong ? "font-semibold text-t1" : "text-t2", row.tone === "bad" && "bg-bad-tint", row.tone === "soft" && "bg-soft", PHONE_ROW)} style={grid}>
            {row.cells.map((cell, index) => {
              const head = columns[index]?.head;
              return <div key={columns[index]?.key ?? index} role={index === 0 ? "rowheader" : "cell"} data-label={typeof head === "string" ? head : undefined} className={cn("min-w-0 text-start", PHONE_CELL)}>{cell}</div>;
            })}
          </div>
        ))}
      </div>
    </div>
  );
}
