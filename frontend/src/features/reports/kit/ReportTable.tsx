import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

export interface Column { key: string; head: ReactNode }
export interface TableRow { key: string; cells: ReactNode[]; strong?: boolean }

/**
 * A table of a report. Every heading and every value starts at its column's start edge, numbers too (the owner's rule for all tables).
 * `cols` is the grid of the columns; `min` lets a wide one scroll in its own box.
 */
export function ReportTable({ label, columns, rows, cols, min }: { label: string; columns: Column[]; rows: TableRow[]; cols?: string; min?: number }) {
  const grid = { gridTemplateColumns: cols ?? `repeat(${columns.length}, minmax(0, 1fr))` };
  return (
    <div className="min-w-0 overflow-x-auto">
      <div role="table" aria-label={label} style={min ? { minWidth: min } : undefined}>
        <div role="row" className="grid items-end gap-x-3 border-b border-line-panel px-2.5 py-2" style={grid}>
          {columns.map((column) => <div key={column.key} role="columnheader" className="min-w-0 text-start text-[12px] font-semibold leading-[1.5] text-t3">{column.head}</div>)}
        </div>
        {rows.map((row) => (
          <div key={row.key} role="row" className={cn("grid min-h-8 items-center gap-x-3 border-b border-line px-2.5 py-0.5 text-[13px]", row.strong ? "font-semibold text-t1" : "text-t2")} style={grid}>
            {row.cells.map((cell, index) => <div key={columns[index]?.key ?? index} role={index === 0 ? "rowheader" : "cell"} className="min-w-0 text-start">{cell}</div>)}
          </div>
        ))}
      </div>
    </div>
  );
}
