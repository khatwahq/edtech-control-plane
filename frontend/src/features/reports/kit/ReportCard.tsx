import { type ReactNode, useState } from "react";

import { SegmentedControl } from "@/components/ui/segmented-control";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { unbroken } from "./unbroken";

/** A card of a report: its title, one line under it, and "Chart / Table" when it has both. `foot` stays under either. */
export function ReportCard({ title, sub, chart, table, action, foot }: {
  title: string; sub?: ReactNode; chart?: ReactNode; table?: ReactNode; action?: ReactNode; foot?: ReactNode;
}) {
  const tx = useBoardText();
  const [view, setView] = useState("chart");
  const both = chart !== undefined && table !== undefined;
  return (
    <section aria-label={title} className="flex min-w-0 flex-col gap-3 rounded-xl border border-line p-4">
      <div className="flex items-center gap-2.5">
        <div className="flex min-w-0 flex-col gap-0.5">
          <h2 className="m-0 text-[14.5px] font-semibold text-t1">{title}</h2>
          {sub && <p className="m-0 text-[12.5px] leading-[1.65] text-t3">{unbroken(sub)}</p>}
        </div>
        <span className="ms-auto inline-flex flex-none items-center gap-2">
          {action}
          {both && <SegmentedControl size="sm" label={`${title}: ${tx("how to show it")}`} value={view} onValueChange={setView} className="[&>*]:h-[22px] [&>*]:px-[9px]! [&>*]:text-[11.5px]!"
            options={[{ value: "chart", label: tx("Chart") }, { value: "table", label: tx("Table") }]} />}
        </span>
      </div>
      {both ? (view === "chart" ? chart : table) : chart ?? table}
      {foot && <p className="m-0 text-[12.5px] leading-[1.65] text-t3">{unbroken(foot)}</p>}
    </section>
  );
}

/** What stands in a card that has nothing to draw: one sentence, never an empty chart. */
export function CardNote({ children }: { children: ReactNode }) {
  return <p className="m-0 flex min-h-[120px] flex-1 items-center justify-center rounded-lg bg-soft px-6 py-5 text-center text-[12.5px] leading-[1.7] text-t3">{children}</p>;
}
