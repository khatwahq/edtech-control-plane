import { ExportBoardIcon } from "@/components/layout/boardIcons";
import { Button } from "@/components/ui/button";
import { VendorAvatar, Soon } from "@/features/finance/expenses/bits";
import { useT } from "@/i18n";
import { cn } from "@/lib/utils";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { CardNote, ReportCard } from "../kit/ReportCard";
import { ReportTable } from "../kit/ReportTable";
import type { CrmActivityReport } from "../reportsApi";
import { countText, percentOf } from "../words";
import { waitText } from "./words";

const mono = (text: string) => <span className="font-mono">{text}</span>;
const percent = (bp: number | null) => (bp === null ? "—" : percentOf(bp));

/** What each person did, and what came of it. */
export function SellersTable({ report }: { report: CrmActivityReport }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const title = fill("Who needs help?");
  const rows = report.sellers;
  if (rows.length === 0) return <ReportCard title={title} chart={<CardNote>{fill("Nobody logged anything in this period.")}</CardNote>} />;
  const waits = rows.flatMap((row) => (row.first_response_minutes === null ? [] : [{ row, minutes: row.first_response_minutes }])).sort((a, b) => b.minutes - a.minutes);
  // named only when clearly slower than the next one: twice as long, and over an hour
  const slowest = waits.length > 1 && waits[0]!.minutes >= 60 && waits[0]!.minutes >= waits[1]!.minutes * 2 ? waits[0]! : null;
  const least = [...rows].sort((a, b) => a.won - b.won);
  const winsLeast = slowest && least[0]!.seller.id === slowest.row.seller.id && least[1] !== undefined && least[1].won > least[0]!.won;
  const sub = !slowest ? undefined : fill(winsLeast ? "{seller} makes the first contact after {time}, and wins the least." : "{seller} makes the first contact after {time}.", { seller: slowest.row.seller.name, time: waitText(slowest.minutes, language) });
  return (
    <ReportCard title={title} sub={sub} foot={fill("Calls, WhatsApp and demos count for who logged them. Won leads, first contact and late follow-ups count for whom they are assigned to.")}
      action={<Soon><Button variant="ghost" size="compact" disabled><ExportBoardIcon aria-hidden="true" strokeWidth={1.75} className="size-3.5" />Excel</Button></Soon>}
      table={<ReportTable label={title} min={860} cols="1.7fr repeat(8, minmax(0, 1fr))"
        columns={["Assigned to · report", "Calls · report", "Answered · report", "WhatsApp", "Demos · report", "Won · report", "Won of demos", "First contact", "Late · report"].map((head) => ({ key: head, head: fill(head) }))}
        rows={rows.map((row) => ({ key: row.seller.id, cells: [
          <span key="who" className="flex min-w-0 items-center gap-2 py-1"><VendorAvatar name={row.seller.name} /><span dir="auto" title={row.seller.name} className="block w-fit max-w-full truncate font-medium text-t1">{row.seller.name}</span></span>,
          mono(countText(row.calls)), mono(percent(row.answered_bp)), mono(countText(row.whatsapp)), mono(countText(row.demos)), <span key="won" className="font-mono font-semibold text-t1">{countText(row.won)}</span>, mono(percent(row.won_of_demos_bp)),
          <span key="wait" className={cn(row === slowest?.row && "text-bad")}>{row.first_response_minutes === null ? "—" : waitText(row.first_response_minutes, language)}</span>,
          <span key="late" className={cn("font-mono", row.overdue > 0 && "font-semibold text-bad")}>{countText(row.overdue)}</span>,
        ] }))} />} />
  );
}
