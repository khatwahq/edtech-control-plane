import { useClientOptions } from "@/features/finance/expenses/useExpenseData";
import { ServerBoardIcon } from "@/components/layout/boardIcons";
import { useT } from "@/i18n";
import { formatClock } from "@/lib/datetime";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

import { waitText } from "../crm/words";
import { Change, KpiCard, NotMeasured } from "../kit/Figures";
import { ReportBody } from "../kit/ReportFrame";
import { ReportShell } from "../kit/ReportShell";
import { ReportEmpty } from "../kit/ReportStates";
import { type OperationsReport, useGetOperationsReportQuery } from "../reportsApi";
import { useReportFilters } from "../useReportFilters";
import { againstText, counted, countText, numberWord, percentOf, SERVERS } from "../words";
import { AlertsCard, DeploymentsCard, VersionsCard } from "./ChangeCards";
import { DisksCard, RecoveryCard, ResponseCard } from "./SpeedCards";
import { UptimeTable } from "./UptimeTable";
import { uptimeText } from "./words";

/**
 * Reports, Operations (Screen 81): the servers in service that this person reaches, how long they were up, and what was deployed on them
 * (docs/design/reports.md §5). Deployments and alerts have permissions of their own; without them their blocks are not here.
 */
export function OperationsReportPage() {
  const fill = useFilledBoardText();
  const { language } = useT();
  const filters = useReportFilters();
  const { clients } = useClientOptions();
  const query = useGetOperationsReportQuery(filters.params);
  const data = query.isError ? undefined : query.currentData;
  const chosen = data?.client && !clients.some((client) => client.id === data.client!.id) ? [data.client] : [];

  return (
    <ReportShell current="operations" filters={filters} clients={[...clients, ...chosen]} period={data?.period} before={data?.compared_with} partial={data && !data.uptime.starts_at && data.measured < data.servers}
      source={data && data.servers > 0 && (data.uptime.starts_at ? fill("The checks of today begin at {time}.", { time: formatClock(data.uptime.starts_at) }) : data.servers === 1 ? fill(data.measured === 1 ? "The server is checked." : "The server is not checked.") : fill(data.measured === 0 ? "None of {servers} is checked." : data.measured === 1 ? "One of {servers} is checked." : "{n} of {servers} are checked.", { n: numberWord(data.measured, language), servers: counted(data.servers, language, SERVERS) }))}>
      <ReportBody query={query} filters={filters}>
        {(report) => report.servers === 0 ? (
          <ReportEmpty icon={ServerBoardIcon} title={report.client ? fill("{name} has no server in service", { name: report.client.name }) : fill("No server in service yet")} text={fill("A server shows here once it is in service.")} />
        ) : (
          <>
            <OperationsKpis report={report} compare={filters.compare} />
            <UptimeTable report={report} />
            <div className="grid grid-cols-1 gap-3.5 min-[1100px]:grid-cols-[repeat(auto-fit,minmax(300px,1fr))]">
              {!report.deployments.hidden && <DeploymentsCard deployments={report.deployments} />}{!report.alerts.hidden && <AlertsCard alerts={report.alerts} />}<VersionsCard report={report} />
            </div>
            <div className="grid grid-cols-1 gap-3.5 min-[1100px]:grid-cols-2"><DisksCard disks={report.disks} /><ResponseCard rows={report.response} /></div>
            <RecoveryCard rows={report.recovery} />
          </>
        )}
      </ReportBody>
    </ReportShell>
  );
}

function OperationsKpis({ report, compare }: { report: OperationsReport; compare: boolean }) {
  const fill = useFilledBoardText();
  const { language } = useT();
  const { uptime, deployments, alerts, versions } = report;
  const before = compare ? report.compared_with : null;
  const none = <span className="text-[16px] font-medium tracking-normal"><NotMeasured /></span>;
  return (
    <div className="grid grid-cols-2 gap-3 min-[1000px]:grid-cols-[repeat(auto-fit,minmax(200px,1fr))]">
      <KpiCard label={fill("Servers up")} sub={uptime.starts_at ? fill("The checks begin at {time}", { time: formatClock(uptime.starts_at) }) : uptime.bp === null ? fill("No server is checked") : uptime.down_minutes === 0 ? fill("Never down in this period") : fill("Down for {time} in this period", { time: waitText(uptime.down_minutes, language) })}>
        {uptime.bp === null ? none : <bdi dir="ltr" className="font-sans">{uptimeText(uptime.bp)}</bdi>}
      </KpiCard>
      {!deployments.hidden && (
        <KpiCard label={fill("Deployments that worked")} sub={deployments.success_bp === null ? fill("No deployment ended in this period") : fill("{a} of {b}", { a: deployments.worked, b: deployments.worked + deployments.failed })}>
          {deployments.success_bp === null ? "—" : <bdi dir="ltr" className="font-sans">{percentOf(deployments.success_bp)}</bdi>}
        </KpiCard>
      )}
      {!alerts.hidden && (
        <KpiCard label={fill("Alerts · report")} sub={!before ? null : alerts.change_bp === null ? fill("Nothing to compare with") : <Change bp={alerts.change_bp} up="bad" against={againstText(before, language, fill)} />}>{countText(alerts.count)}</KpiCard>
      )}
      <KpiCard label={fill("On the newest version")} sub={versions.newest ? <bdi dir="ltr" className="font-sans">{versions.newest}</bdi> : fill("No version is offered yet")}>
        {versions.newest ? <bdi dir="ltr" className="font-sans">{versions.on_newest}/{report.servers}</bdi> : "—"}
      </KpiCard>
    </div>
  );
}
