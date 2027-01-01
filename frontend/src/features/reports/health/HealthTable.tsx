import { ExportBoardIcon } from "@/components/layout/boardIcons";
import { Button } from "@/components/ui/button";
import { Mono, Soon } from "@/features/finance/expenses/bits";
import { useT } from "@/i18n";
import { cairoToday } from "@/lib/datetime";
import { cn } from "@/lib/utils";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { ClientName, Growth, NotMeasuredBox } from "../kit/Figures";
import { ReportCard } from "../kit/ReportCard";
import { ReportTable } from "../kit/ReportTable";
import { FILL } from "../kit/tones";
import type { HealthReport, HealthRow } from "../reportsApi";
import { counted, countText, DAYS, numberWord } from "../words";
import { daysSince, sinceText, STATE, whyText } from "./words";

const COLS = "minmax(0,1.35fr) minmax(98px,1fr) 74px 74px 74px 74px 62px 74px 78px 106px minmax(0,1.4fr)";
const QUIET = 2; // a report older than this many days is worth a colour: it comes every night

function Count({ value }: { value: number | null }) {
  return value === null ? <NotMeasuredBox /> : <Mono>{countText(value)}</Mono>;
}

function Payment({ late }: { late: number }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const bad = late > 0;
  return (
    <span className={cn("inline-flex h-5 items-center gap-1.5 whitespace-nowrap rounded-[5px] px-[7px] text-[12px] font-medium", bad ? "bg-bad-tint text-bad" : "bg-ok-tint text-ok-text")}>
      <span aria-hidden="true" className={cn("size-1.5 rounded-full", bad ? FILL.bad : FILL.ok)} />{bad ? fill("{days} late", { days: counted(late, language, DAYS) }) : fill("Nothing late")}
    </span>
  );
}

/** Every client with its score, the lowest first, then those that could not be scored. */
export function HealthTable({ report }: { report: HealthReport }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const title = fill("All clients, those at risk first");
  const heads = ["Client · section", "Health · report", "Students · report", "Active 7", "Active 30", "Growth", "Last report", "Features · report", "AI minutes", "Payment · report", "Why · report"];
  const cells = (row: HealthRow) => {
    const known = Object.values(row.features).filter((value) => value !== null);
    const gap = row.last_report ? daysSince(row.last_report, report.as_of) : null;
    return [
      <ClientName name={row.client.name} />,
      row.score === null ? <NotMeasuredBox /> : (
        <span className="inline-flex items-center gap-2 whitespace-nowrap"><bdi className="font-sans text-[15px] font-semibold text-t1">{row.score}</bdi><span aria-hidden="true" className={cn("size-[7px] rounded-full", FILL[STATE[row.state].fill])} /><span className="text-[12.5px]">{fill(STATE[row.state].label)}</span></span>
      ),
      <Count value={row.students} />, <Count value={row.active_7d} />, <Count value={row.active_30d} />,
      row.growth_bp === null ? <NotMeasuredBox /> : <Growth bp={row.growth_bp} />,
      <span className={cn("text-[12.5px]", (gap === null || gap >= QUIET) && "font-medium text-warn-text")}>{gap === null ? fill("Never") : gap === 0 ? fill(report.as_of === cairoToday() ? "Today · report" : "Same day") : sinceText(gap, language, fill)}</span>,
      known.length === 0 ? <NotMeasuredBox /> : <span className="text-[12.5px]">{fill("{a} of {b}", { a: known.filter(Boolean).length, b: known.length })}</span>,
      <Count value={row.ai_minutes_30d === null ? null : Math.round(row.ai_minutes_30d)} />,
      <Payment late={row.days_late} />,
      <span className="block text-[12.5px] leading-[1.6] text-t1">{whyText(row, language, fill)}</span>,
    ];
  };
  const { totals } = report;
  return (
    <ReportCard title={title} action={<Soon><Button variant="ghost" size="compact" disabled><ExportBoardIcon aria-hidden="true" strokeWidth={1.75} className="size-3.5" />Excel</Button></Soon>}
      table={<ReportTable tall gap={8} label={title} cols={COLS} min={1060} columns={heads.map((head) => ({ key: head, head: fill(head) }))}
        rows={[
          ...report.rows.map((row) => ({ key: row.client.id, tone: row.state === "at_risk" ? "bad" as const : undefined, cells: cells(row) })),
          ...(report.rows.length > 1 ? [{ key: "total", strong: true, tone: "soft" as const, cells: [fill(report.measured === 1 ? "Total (one measured)" : "Total ({n} measured)", { n: numberWord(report.measured, language) }), null, <Count value={totals.students} />, <Count value={totals.active_7d} />, <Count value={totals.active_30d} />, null, null, null, <Count value={totals.ai_minutes_30d === null ? null : Math.round(totals.ai_minutes_30d)} />, null, null] }] : []),
        ]} />} />
  );
}
