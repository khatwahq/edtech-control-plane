import { Num } from "@/components/ds/Num";
import { Skeleton } from "@/components/ui/skeleton";
import { useNarrow } from "@/lib/useNarrow";
import { cn } from "@/lib/utils";
import { useBoardText } from "@/pages/designV2/useBoardText";

import type { ActivitySummary } from "../crmApi";
import { initials } from "../format";

type Seller = ActivitySummary["sellers"][number];
const COLS = "grid grid-cols-[minmax(180px,1.4fr)_130px_130px_140px_minmax(0,1.6fr)] items-center gap-x-3 px-3.5";
const FIGURES = [{ key: "calls_today", name: "Calls today" }, { key: "calls_week", name: "Calls this week" }, { key: "leads_contacted_week", name: "Leads contacted" }] as const;

function Who({ name }: { name: string }) {
  return (
    <span className="flex min-w-0 items-center gap-2.5 text-[13.5px] font-medium text-t1">
      <span aria-hidden="true" className="flex size-[26px] flex-none items-center justify-center rounded-full bg-track text-[11px] font-semibold text-t2">{initials(name)}</span>
      <span dir="auto" className="truncate">{name}</span>
    </span>
  );
}

/** Follow-ups done this week against the ones overdue now, as one bar and its two numbers. */
function FollowUps({ seller: { followups_done_week: done, followups_overdue: late } }: { seller: Seller }) {
  const tx = useBoardText();
  const share = done + late ? (done / (done + late)) * 100 : 0;
  return (
    <span className="flex min-w-0 items-center gap-2.5 text-[12.5px]">
      <span aria-hidden="true" className="flex h-1.5 min-w-0 max-w-[200px] flex-1 overflow-hidden rounded-full bg-track">
        {done + late > 0 && <><span className="bg-primary" style={{ width: `${share}%` }} /><span className="flex-1 bg-bad" /></>}
      </span>
      <span className="sr-only">{tx("Done · section")}</span><Num className="font-mono font-semibold text-t1">{done}</Num>
      <span aria-hidden="true" className="text-t3">·</span>
      <span className="sr-only">{tx("Overdue")}</span><Num className={cn("font-mono font-semibold", late ? "text-bad" : "text-t3")}>{late}</Num>
    </span>
  );
}

/** Each salesperson's calls, leads and follow-ups; undefined while loading. */
export function SellersTable({ sellers }: { sellers: Seller[] | undefined }) {
  const tx = useBoardText();
  const narrow = useNarrow();
  if (sellers && !sellers.length) return null;
  if (narrow) {
    return (
      <ul aria-label={tx("Salespeople")} aria-busy={!sellers} className="m-0 list-none rounded-xl border border-line p-0">
        {!sellers && <li className="p-3.5"><Skeleton aria-hidden className="h-24 rounded-lg" /></li>}
        {sellers?.map((seller) => (
          <li key={seller.id} className="flex flex-col gap-2.5 border-b border-line p-3.5 last:border-b-0">
            <Who name={seller.name} />
            <dl className="m-0 grid grid-cols-3 gap-2">
              {FIGURES.map(({ key, name }) => <div key={key} className="flex min-w-0 flex-col items-start gap-0.5"><dt className="text-[11.5px] text-t3">{tx(name)}</dt><dd className="m-0 text-[13px] font-semibold text-t1"><Num className="font-mono">{seller[key]}</Num></dd></div>)}
            </dl>
            <span className="text-[11.5px] text-t3">{tx("Follow-ups: done · overdue")}</span>
            <FollowUps seller={seller} />
          </li>
        ))}
      </ul>
    );
  }
  return (
    <div className="overflow-x-auto rounded-xl border border-line px-1.5 pt-1.5 [scrollbar-width:thin]">
      <div role="table" aria-label={tx("Salespeople")} aria-busy={!sellers} className="min-w-[800px]">
        <div role="row" className={cn(COLS, "border-b border-line py-2.5 text-[12px] font-medium text-t3")}>
          {["Salesperson", ...FIGURES.map(({ name }) => name), "Follow-ups: done · overdue"].map((name) => <span key={name} role="columnheader" className="whitespace-nowrap">{tx(name)}</span>)}
        </div>
        <div role="rowgroup" className="flex flex-col gap-0.5 pt-1">
          {!sellers && <Skeleton aria-hidden className="mb-1.5 h-[132px] rounded-lg" />}
          {sellers?.map((seller) => (
            <div key={seller.id} role="row" className={cn(COLS, "h-11")}>
              <span role="cell" className="min-w-0"><Who name={seller.name} /></span>
              {FIGURES.map(({ key }) => <span key={key} role="cell" className="text-[13px] font-semibold text-t1"><Num className="font-mono">{seller[key]}</Num></span>)}
              <span role="cell" className="min-w-0"><FollowUps seller={seller} /></span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
