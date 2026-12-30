import { LeadsIcon } from "@/components/layout/boardIcons";
import { useT } from "@/i18n";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { BigMoney, Change, KpiCard } from "../kit/Figures";
import { LeftOut } from "../kit/LeftOut";
import { ReportBody } from "../kit/ReportFrame";
import { ReportShell } from "../kit/ReportShell";
import { ReportEmpty } from "../kit/ReportStates";
import { UnknownCard } from "../kit/UnknownCard";
import { type SalesReport, useGetSalesReportQuery } from "../reportsApi";
import { useReportFilters } from "../useReportFilters";
import { againstText, counted, countText, percentOf } from "../words";
import { ArrivalsCard, ForecastCard, FunnelCard, StageDaysCard } from "./PipelineCards";
import { LostCard, PackagesCard, SourcesTable, StuckCard, SubjectsCard } from "./LeadCards";
import { UNKNOWN } from "./words";

const PAIR = "grid grid-cols-1 gap-3.5 min-[1100px]:grid-cols-2";
const OPEN_LEADS: Parameters<typeof counted>[2] = {
  en: ["lead open", "leads open"], ar: ["عميل محتمل واحد مفتوح", "عميلين محتملين مفتوحين", "عملاء محتملين مفتوحين", "عميل محتمل مفتوح"],
};
const isEmpty = (report: SalesReport) => report.new.count + report.won.count + report.lost.count + report.open.count === 0;

/**
 * Reports, CRM sales (Screen 80): the leads that came in and where they are now, those that ended, and what the open ones are worth
 * (docs/design/reports.md §7). A lead is not a client, so there is no client filter and a client in the link is not sent.
 */
export function SalesReportPage() {
  const fill = useFilledBoardText();
  const filters = useReportFilters();
  const query = useGetSalesReportQuery({ ...filters.params, client: undefined });
  const data = query.isError ? undefined : query.currentData;

  return (
    <ReportShell current="sales" filters={filters} clients={null} period={data?.period} before={data?.compared_with}
      source={data && (data.scope === "all" ? fill("From the CRM: every lead is counted.") : fill("From the CRM: your own leads only."))}>
      <ReportBody query={query} filters={filters}>
        {(report) => isEmpty(report) ? <ReportEmpty icon={LeadsIcon} title={fill("No lead here yet")} text={fill("Leads that come in, are won or are lost in this period show here.")} /> : (
          <>
            <LeftOut lists={[report.open.without_rate]} />
            <SalesKpis report={report} compare={filters.compare} />
            <div className={PAIR}><ArrivalsCard report={report} /><FunnelCard report={report} /></div>
            <div className={PAIR}><StageDaysCard report={report} /><ForecastCard report={report} /></div>
            <StuckCard report={report} />
            <div className={PAIR}><LostCard report={report} /><PackagesCard report={report} /></div>
            <div className={PAIR}><SubjectsCard report={report} />
              {report.not_recorded.length > 0 && <UnknownCard why={fill("A lead has no field for its students, and a source has none for what we spend on it.")} questions={report.not_recorded.map((name) => fill(UNKNOWN[name] ?? name))} />}</div>
            <SourcesTable report={report} />
          </>
        )}
      </ReportBody>
    </ReportShell>
  );
}

function SalesKpis({ report, compare }: { report: SalesReport; compare: boolean }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const before = compare ? report.compared_with : null;
  const change = (bp: number | null) => (!before ? null : bp === null ? fill("Nothing to compare with") : <Change bp={bp} against={againstText(before, language, fill)} />);
  const { conversion, open } = report;
  const worth = counted(open.count, language, OPEN_LEADS);
  return (
    <div className="grid grid-cols-2 gap-3 min-[1000px]:grid-cols-4">
      <KpiCard label={fill("New leads")} sub={change(report.new.change_bp)}>{countText(report.new.count)}</KpiCard>
      <KpiCard label={fill("Won · report")} sub={change(report.won.change_bp)}>{countText(report.won.count)}</KpiCard>
      <KpiCard label={fill("Conversion")} sub={conversion.bp === null ? fill("No lead came in") : fill("{won} of the {all} that came in", { won: conversion.won, all: conversion.of })}>
        {conversion.bp === null ? "—" : <bdi dir="ltr" className="font-sans">{percentOf(conversion.bp)}</bdi>}
      </KpiCard>
      <KpiCard label={fill("Worth of the open leads")} sub={open.without_estimate > 0 ? `${worth} · ${fill("{n} without an estimate", { n: open.without_estimate })}` : worth}><BigMoney minor={open.amount_minor} /></KpiCard>
    </div>
  );
}
