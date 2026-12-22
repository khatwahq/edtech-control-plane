import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

import { Num } from "./Num";

export interface Kpi {
  label: string;
  value: ReactNode;
  /** The line under the value; coloured only when the tone says so. */
  subline?: ReactNode;
  tone?: "danger" | "success" | "neutral";
}

const TONE = { danger: "text-danger", success: "text-positive", neutral: "text-t3" } as const;

/** The KPI strip: four columns between a top and a bottom line, a thin line between the columns, no box. */
export function KpiStrip({ items, className }: { items: Kpi[]; className?: string }) {
  return (
    <dl className={cn("grid grid-cols-2 border-y border-line sm:grid-cols-[repeat(4,minmax(0,1fr))]", className)}>
      {items.map((item, index) => (
        <div key={item.label}
          className={cn(
            "flex min-w-0 flex-col gap-1.5 py-[18px] sm:border-s sm:border-line sm:ps-7 sm:pe-7 sm:first:border-s-0 sm:first:ps-0 sm:last:pe-0",
            index % 2 === 1 ? "max-sm:border-s max-sm:border-line max-sm:ps-6" : "max-sm:pe-6",
            index >= 2 && "max-sm:border-t max-sm:border-line",
          )}>
          <dt className="text-meta font-medium text-t3">{item.label}</dt>
          <dd className="m-0 whitespace-nowrap text-kpi font-semibold tracking-kpi text-t1">
            <Num plain>{item.value}</Num>
          </dd>
          {item.subline ? <dd className={cn("m-0 whitespace-nowrap text-meta", TONE[item.tone ?? "neutral"])}>{item.subline}</dd> : null}
        </div>
      ))}
    </dl>
  );
}
