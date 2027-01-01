import { LeadsIcon } from "@/components/layout/boardIcons";
import { useT } from "@/i18n";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { Change, KpiCard, NotMeasured } from "../kit/Figures";
import { ReportBody } from "../kit/ReportFrame";
import { ReportShell } from "../kit/ReportShell";
import { ReportEmpty } from "../kit/ReportStates";
import { type CrmActivityReport, useGetCrmActivityReportQuery } from "../reportsApi";
import { useReportFilters } from "../useReportFilters";
import { againstText, countText, percentOf } from "../words";
import { CallTimesCard } from "./CallTimesCard";
import { SellersTable } from "./SellersTable";
import { ContactsCard, DemosCard, OnTimeCard, OutcomesCard, SpeedCard, WeeksCard } from "./WorkCards";
import { waitParts } from "./words";

const PAIR = "grid grid-cols-1 gap-3.5 min-[1100px]:grid-cols-2";
const isEmpty = (report: CrmActivityReport) => report.sellers.length === 0 && report.overdue.count === 0 && report.by_week.every((row) => row.calls + row.whatsapp + row.meetings === 0) && report.demos.every((row) => row.booked === 0);

/**
 * Reports, CRM follow-up (Screen 84): what the sellers did and what came of it (docs/design/reports.md §8). A contact is a logged call,
 * WhatsApp, meeting or demo. There is no client filter: a lead is not a client.
 */
export function CrmActivityReportPage() {
  const fill = useFilledBoardText();
  const filters = useReportFilters();
  const query = useGetCrmActivityReportQuery({ ...filters.params, client: undefined });
  const data = query.isError ? undefined : query.currentData;

  return (
    <ReportShell current="crm-activity" filters={filters} clients={null} period={data?.period} before={data?.compared_with}
      source={data && (data.scope === "all" ? fill("From the activity log of the CRM.") : fill("From the activity log of the CRM: your own leads only."))}>
      <ReportBody query={query} filters={filters}>
        {(report) => isEmpty(report) ? <ReportEmpty icon={LeadsIcon} title={fill("Nothing was logged yet")} text={fill("Calls, messages, meetings and demos that the team logs in the CRM show here.")} /> : (
          <>
            <ActivityKpis report={report} compare={filters.compare} />
            <div className={PAIR}><WeeksCard report={report} /><SpeedCard report={report} /></div>
            <div className={PAIR}><CallTimesCard report={report} /><ContactsCard report={report} /></div>
            <SellersTable report={report} />
            <div className={PAIR}><OnTimeCard report={report} /><OutcomesCard report={report} /></div>
            <DemosCard report={report} />
          </>
        )}
      </ReportBody>
    </ReportShell>
  );
}

function ActivityKpis({ report, compare }: { report: CrmActivityReport; compare: boolean }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const { calls, answered, first_response: first, overdue } = report;
  const before = compare ? report.compared_with : null;
  const wait = first.median_minutes === null ? null : waitParts(first.median_minutes, language);
  const none = <span className="text-[16px] font-medium tracking-normal"><NotMeasured /></span>;
  return (
    <div className="grid grid-cols-2 gap-3 min-[1000px]:grid-cols-4">
      <KpiCard label={fill("Calls · report")} sub={!before ? null : calls.change_bp === null ? fill("Nothing to compare with") : <Change bp={calls.change_bp} against={againstText(before, language, fill)} />}>{countText(calls.count)}</KpiCard>
      <KpiCard label={fill("Answered · report")} sub={answered.bp === null ? fill("No call in this period") : fill("{a} of {b} calls", { a: countText(answered.count), b: countText(calls.count) })}>
        {answered.bp === null ? none : <bdi dir="ltr" className="font-sans">{percentOf(answered.bp)}</bdi>}
      </KpiCard>
      <KpiCard label={fill("First contact with a lead")} sub={wait ? fill("{unit}, the middle value", { unit: wait.unit }) : fill("No new lead was contacted")}>{wait ? wait.n : none}</KpiCard>
      <KpiCard label={fill("Late follow-ups")} tone={overdue.count > 0 ? "bad" : undefined} sub={<span className={overdue.count > 0 ? "text-bad" : undefined}>{fill("Up to today")}</span>}>{countText(overdue.count)}</KpiCard>
    </div>
  );
}
