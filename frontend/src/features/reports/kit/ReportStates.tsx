import { Archive, type LucideIcon, Users } from "lucide-react";
import type { ReactNode } from "react";

import { Button } from "@/components/ui/button";
import { Bar } from "@/features/finance/expenses/states";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import type { ClientRef } from "../reportsApi";

const HEIGHTS = ["h-[46%]", "h-[72%]", "h-[40%]", "h-[82%]", "h-full", "h-[64%]"];

/** The report while its numbers are on the way (Screen 83): the filters above it already work. */
export function ReportSkeleton({ text, cards = 4 }: { text: string; cards?: number }) {
  return (
    <div role="status" className="flex flex-col gap-2.5">
      <span className="text-[12.5px] text-t3">{text}</span>
      <div aria-hidden="true" className="grid grid-cols-2 gap-3 min-[1000px]:grid-cols-4">
        {Array.from({ length: cards }, (_, index) => <div key={index} className="flex flex-col gap-2.5 rounded-xl border border-line px-4 py-4"><Bar className="h-2.5 w-[55%]" /><Bar className="h-6 w-[70%]" /><Bar className="h-2.5 w-[40%]" /></div>)}
      </div>
      <div aria-hidden="true" className="grid grid-cols-1 gap-3 min-[1000px]:grid-cols-2">
        {[0, 1].map((card) => <div key={card} className="flex flex-col gap-8 rounded-xl border border-line p-4"><Bar className="h-3 w-[30%]" /><div className="flex h-[120px] items-end gap-3.5">{HEIGHTS.map((height) => <span key={height} className={`flex-1 rounded-t-[4px] bg-soft ${height}`} />)}</div></div>)}
      </div>
    </div>
  );
}

/** A report with nothing to show: a dashed box, an icon, what it means and the way on. */
export function ReportEmpty({ icon: Icon, title, text, children }: { icon: LucideIcon; title: string; text: string; children?: ReactNode }) {
  return (
    <div className="flex min-h-[200px] flex-col items-center justify-center gap-2 rounded-xl border border-dashed border-line-panel px-5 py-8 text-center">
      <Icon aria-hidden="true" strokeWidth={1.75} className="size-6 text-t3" />
      <h2 className="m-0 text-[15.5px] font-semibold text-t1">{title}</h2>
      <p className="m-0 max-w-[420px] text-[13px] leading-[1.7] text-t3">{text}</p>
      {children && <div className="flex flex-wrap justify-center gap-2 pt-2">{children}</div>}
    </div>
  );
}

/** A page of clients with none in it: there is none yet, or the one asked for is archived. */
export function NoClients({ client, text, onAll }: { client: ClientRef | null; text: string; onAll: () => void }) {
  const fill = useFilledBoardText();
  if (!client) return <ReportEmpty icon={Users} title={fill("No live client yet")} text={text} />;
  return (
    <ReportEmpty icon={Archive} title={fill("{name} is archived", { name: client.name })} text={fill("The reports are about the clients there are now.")}>
      <Button size="compact" className="h-7 px-3" onClick={onAll}>{fill("All clients · report")}</Button>
    </ReportEmpty>
  );
}
