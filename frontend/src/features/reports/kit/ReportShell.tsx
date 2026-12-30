import { Info, TriangleAlert } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router";

import { ExportBoardIcon } from "@/components/layout/boardIcons";
import { Button } from "@/components/ui/button";
import { PeriodSegments } from "@/components/ui/period-filter";
import { SelectField } from "@/components/ui/select-field";
import { Switch } from "@/components/ui/switch";
import { useMe } from "@/features/auth/useMe";
import { Soon } from "@/features/finance/expenses/bits";
import { useT } from "@/i18n";
import { formatDayIn } from "@/lib/datetime";
import { cn } from "@/lib/utils";
import { useBoardText, useFilledBoardText } from "@/pages/designV2/useBoardText";

import { REPORT_TABS, type ReportTab } from "../paths";
import type { AskedClient, ClientRef, Span } from "../reportsApi";
import { REPORT_PERIODS, type ReportFilters } from "../useReportFilters";
import { periodSentence } from "../words";

const PERIOD_LABEL: Record<(typeof REPORT_PERIODS)[number], string> = {
  today: "Today · report", "7d": "7 days · report", "30d": "30 days · report", this_month: "This month", last_month: "Last month", this_year: "Year · report", custom: "Custom · report",
};
const TAB = "inline-flex shrink-0 whitespace-nowrap border-b-2 pb-2.5 pt-2 text-[13.5px]";

/** The section's tab bar. A tab carries the period, the client and the comparison to the next report. */
function ReportTabs({ current, query }: { current: ReportTab["id"]; query: string }) {
  const tx = useBoardText();
  const me = useMe();
  return (
    <nav aria-label={tx("Reports")} className="flex gap-6 overflow-x-auto overflow-y-hidden shadow-[inset_0_-1px_0_var(--color-line)] [scrollbar-width:none]">
      {REPORT_TABS.filter((tab) => tab.open(me)).map((tab) => {
        const active = tab.id === current;
        if (!tab.to) return <Soon key={tab.id}><span aria-disabled="true" className={cn(TAB, "cursor-not-allowed border-transparent font-medium text-t3")}>{tx(tab.label)}</span></Soon>;
        return (
          <Link key={tab.id} to={`${tab.to}${query}`} aria-current={active ? "page" : undefined}
            className={cn(TAB, "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring", active ? "border-primary font-semibold text-t1" : "border-transparent font-medium text-t3 hover:text-t1")}>
            {tx(tab.label)}
          </Link>
        );
      })}
    </nav>
  );
}

/**
 * The frame of every report (Screens 75 to 84): the title, the tabs, the period, the client and the comparison, then one line that says
 * which days are shown and where the numbers come from. `clients`: null hides the client filter (a lead is not a client).
 */
export function ReportShell({ current, filters, clients, period, before, sentence, source, partial, asked, moneyCounts, children }: {
  current: ReportTab["id"]; filters: ReportFilters; clients: ClientRef[] | null; period?: Span; before?: Span | null;
  /** The line under the filters, for a report that is of one day and compares nothing: the switch is then not shown. */
  sentence?: string;
  /** Where the numbers come from ("From the panel's own records: the money of every client."); `partial`: some clients are missing from them. */
  source?: ReactNode; partial?: boolean;
  /** The one client the report is of: the shell says whether the company's numbers count it, and since when. `moneyCounts`: its money is in them anyway. */
  asked?: AskedClient | null; moneyCounts?: boolean; children: ReactNode;
}) {
  const tx = useBoardText();
  const fill = useFilledBoardText();
  const { language } = useT();
  const Mark = partial ? TriangleAlert : Info;
  return (
    <div className="flex min-w-0 flex-col gap-[18px] [line-height:normal]">
      <div className="flex items-center gap-3.5">
        <h1 className="m-0 text-[26px] font-semibold leading-[1.3] text-t1">{tx("Reports")}</h1>
        <span className="ms-auto"><Soon><Button variant="secondary" size="compact" className="h-7 px-3 text-[12.5px]!" disabled><ExportBoardIcon aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("Export")}</Button></Soon></span>
      </div>
      <ReportTabs current={current} query={filters.query} />
      <div className="flex flex-wrap items-center gap-2.5">
        <PeriodSegments value={filters.period} custom={filters.custom} options={REPORT_PERIODS.map((value) => ({ value, label: tx(PERIOD_LABEL[value]) }))}
          onSelect={filters.setPeriod} onCustom={filters.setCustom} />
        {clients && (
          <SelectField aria-label={tx("Client · section")} value={filters.client} onValueChange={filters.setClient} className="h-8 w-[170px]"
            options={[{ value: "", label: tx("Client: all") }, ...clients.map((client) => ({ value: client.id, label: client.name }))]} />
        )}
        {sentence === undefined && <label className="ms-auto inline-flex cursor-pointer items-center gap-2 text-[13px] text-t2">
          <Switch checked={filters.compare} onCheckedChange={filters.setCompare} />{tx("Compare with the period before")}
        </label>}
      </div>
      {period && (
        <div className="-mt-1.5 flex flex-wrap items-center gap-x-4 gap-y-1 text-[12.5px] leading-[1.65]">
          <span className="text-t3">{sentence ?? periodSentence(period, filters.compare ? before ?? null : null, language, fill)}</span>
          {source && <span className="ms-auto inline-flex items-center gap-[7px] text-t2 max-sm:ms-0"><Mark aria-hidden="true" strokeWidth={1.75} className={cn("size-3.5 flex-none", partial ? "text-warn-text" : "text-t3")} />{source}{asked?.counted_from && ` ${fill("Counted from {date}.", { date: formatDayIn(asked.counted_from, language) })}`}</span>}
        </div>
      )}
      {asked?.counted === false && (
        <p role="note" className="m-0 flex items-start gap-2.5 rounded-lg bg-soft px-3.5 py-3 text-meta leading-[1.65] text-t2">
          <Info aria-hidden="true" strokeWidth={1.75} className="mt-[3px] size-3.5 shrink-0" />
          <span>{fill("This client is not counted in the company's numbers: it is still a trial, it is our own, or it is archived.")}{moneyCounts && ` ${fill("Only its money is counted.")}`}</span>
        </p>
      )}
      {children}
    </div>
  );
}
