import { useClientOptions } from "@/features/finance/expenses/useExpenseData";
import { useT } from "@/i18n";
import { formatDayIn } from "@/lib/datetime";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";
import { Users } from "lucide-react";

import { KpiCard } from "../kit/Figures";
import { ReportBody } from "../kit/ReportFrame";
import { ReportShell } from "../kit/ReportShell";
import { ReportEmpty } from "../kit/ReportStates";
import { type HealthReport, useGetHealthReportQuery } from "../reportsApi";
import { useReportFilters } from "../useReportFilters";
import { CLIENTS, counted, countText, sinceText } from "../words";
import { FeaturesCard, RulesCard, ScatterCard, TrendCard } from "./HealthCards";
import { HealthTable } from "./HealthTable";

/**
 * Reports, Client health (Screen 77): a score for each client, why, and whether it gets better. All of it is as of one day, and every change is
 * over the 30 days before it (docs/design/reports.md §3), so the comparison switch is not on this page.
 */
export function HealthReportPage() {
  const fill = useFilledBoardText();
  const { language } = useT();
  const filters = useReportFilters();
  const { clients } = useClientOptions();
  const query = useGetHealthReportQuery(filters.params);
  const data = query.isError ? undefined : query.currentData;
  const silent = data ? data.clients - data.measured : 0;
  const chosen = data?.client && !clients.some((client) => client.id === data.client!.id) ? [data.client] : [];

  return (
    <ReportShell current="health" filters={filters} clients={[...clients, ...chosen]} period={data?.period} partial={silent > 0} asked={data?.client}
      sentence={data ? fill("As of {day}. Every change is over the 30 days before it.", { day: formatDayIn(data.as_of, language) }) : ""}
      source={data && `${silent > 0 ? fill("Platform numbers from {n} of {clients}. {silent} sent no report and show as “Not measured”.", { n: data.measured, clients: counted(data.clients, language, CLIENTS), silent: silent })
        : fill("Platform numbers from all {clients}.", { clients: counted(data.clients, language, CLIENTS) })}${sinceText(data.client, language, fill)}`}>
      <ReportBody query={query} filters={filters}>
        {(report) => report.rows.length === 0 ? <ReportEmpty icon={Users} title={fill("No live client yet")} text={fill("The first client that goes live shows here, with a score after its first report.")} /> : (
          <>
            <HealthKpis report={report} />
            <HealthTable report={report} />
            <div className="grid grid-cols-1 gap-3.5 min-[1100px]:grid-cols-2"><ScatterCard report={report} /><TrendCard report={report} /></div>
            <FeaturesCard report={report} />
            <RulesCard report={report} />
          </>
        )}
      </ReportBody>
    </ReportShell>
  );
}

function HealthKpis({ report }: { report: HealthReport }) {
  const fill = useFilledBoardText();
  const { counts, rules } = report;
  return (
    <div className="grid grid-cols-2 gap-3 min-[1000px]:grid-cols-4">
      <KpiCard label={fill("At risk")} tone={counts.at_risk > 0 ? "bad" : undefined} sub={fill("A score under {n}", { n: rules.watch_from })}>{countText(counts.at_risk)}</KpiCard>
      <KpiCard label={fill("To watch")} sub={fill("{a} to {b} · report", { a: rules.watch_from, b: rules.healthy_from - 1 })}>{countText(counts.watch)}</KpiCard>
      <KpiCard label={fill("Healthy · report")} sub={fill("{n} and over", { n: rules.healthy_from })}>{countText(counts.healthy)}</KpiCard>
      <KpiCard label={fill("Not measured")} sub={fill("No report, so no score")}>{countText(counts.not_measured)}</KpiCard>
    </div>
  );
}
