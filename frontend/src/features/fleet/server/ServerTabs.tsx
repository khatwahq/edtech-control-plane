import { Archive, Bell, KeyRound, Rocket, Server as ServerIcon, type LucideIcon } from "lucide-react";
import { type ReactNode, useState } from "react";
import { Link } from "react-router";

import { alertReaders } from "@/components/layout/navigation";
import { Button } from "@/components/ui/button";
import { QueryError } from "@/components/ui/query-error";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { Spinner } from "@/components/ui/spinner";
import { StatusBadge } from "@/components/ui/status-badge";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { useT } from "@/i18n";
import { ALERT_KIND_TITLES } from "@/i18n/alertKinds";
import { cairoDayOf, formatClock, formatInstantDayIn, formatLongDay } from "@/lib/datetime";
import { cn } from "@/lib/utils";
import { Mono } from "@/pages/designV2/Board";
import { useBoardText, useFilledBoardText } from "@/pages/designV2/useBoardText";

import { SoonButton } from "../ClientsBoard";
import { Card } from "../hub/parts";
import { certificateOf } from "../serversBoardData";
import { Grid, Line, Lines, Missing, Pager, Words, YesNo } from "./pieces";
import {
  type ActivityFilter, type ServerActivityItem, type ServerMetrics, type ServerPageData,
  useGetServerActivityQuery, useGetServerAlertsQuery, useGetServerBackupsQuery, useGetServerDeploymentsQuery, useGetServerMetricsQuery,
} from "./serverPageApi";
import { activityLine, clockOf, lasted, resultOf, sizeOf } from "./serverWords";
import { useWhen } from "./useWhen";

const Quiet = ({ children }: { children: ReactNode }) => <p className="m-0 rounded-xl border border-dashed border-line-panel px-5 py-8 text-center text-[13px] text-t3">{children}</p>;

/** Loading, a failure with the way to try again, or the answer. */
function Read<T>({ query, children }: { query: { currentData?: T; isError: boolean; error?: unknown; refetch: () => unknown }; children: (data: T) => ReactNode }) {
  const tx = useBoardText();
  if (query.isError) return <QueryError title={tx("Could not load")} error={query.error} retry={() => void query.refetch()} />;
  return query.currentData ? <>{children(query.currentData)}</> : <Spinner />;
}

export function DeploymentsTab({ id }: { id: string }) {
  const tx = useBoardText();
  const when = useWhen();
  const query = useGetServerDeploymentsQuery(id);
  return (
    <Read query={query}>{({ results }) => !results.length ? <Quiet>{tx("No deploy on this server yet.")}</Quiet> : (
      <Grid label={tx("Deployments")} columns="grid-cols-[90px_minmax(0,1.2fr)_minmax(0,1fr)_140px_80px_110px]" heads={[tx("Version"), tx("When"), tx("By"), tx("Result"), tx("Duration"), ""]}
        rows={results.map((row) => {
          const [tone, word] = resultOf(row);
          return { key: row.id, cells: [
            <Mono key="v" className="text-[12.5px] font-medium text-t1">{row.tag}</Mono>, when(row.started_at ?? row.created_at), <span key="b" dir="auto" className="inline-block max-w-full truncate align-middle text-[13.5px]">{row.requested_by}</span>,
            <StatusBadge key="r" dot tone={tone}>{tx(word)}</StatusBadge>, <Mono key="d" className="text-[12px] text-t2">{clockOf(row.started_at, row.finished_at) ?? "—"}</Mono>,
            <span key="o" className="flex justify-end"><Button asChild variant="ghost" size="compact"><Link to={`/deployments/${encodeURIComponent(row.id)}`}>{tx("Open log")}</Link></Button></span>,
          ] };
        })} foot={tx("Duration is minutes:seconds. Every deploy keeps its log.")} />
    )}</Read>
  );
}

export function BackupsTab({ id }: { id: string }) {
  const tx = useBoardText();
  const fill = useFilledBoardText();
  const when = useWhen();
  const [page, setPage] = useState(1);
  const query = useGetServerBackupsQuery({ id, page });
  return (
    <Read query={query}>{(data) => {
      const last = [data.latest.nightly?.last_ok, data.latest.predeploy?.last_ok].filter((run) => !!run).sort((a, b) => b.stamp.localeCompare(a.stamp))[0];
      return (
        <div className="grid grid-cols-1 items-start gap-6 min-[1180px]:grid-cols-[360px_minmax(0,1fr)]">
          <Card title={tx("Backups")}>
            <Lines>
              <Line narrow label={tx("Last backup")}>{last ? <Words>{when(last.stamp)}</Words> : <Missing>None yet</Missing>}</Line>
              <Line narrow label={tx("Size")}>{last?.size_bytes ? <Mono className="text-[13px] font-medium text-t1">{sizeOf(last.size_bytes)}</Mono> : <Missing>Not reported</Missing>}</Line>
              <Line narrow label={tx("Last off-site copy")}>{data.latest.offsite?.last_ok ? <Words>{when(data.latest.offsite.last_ok.stamp)}</Words> : <Missing>None yet</Missing>}</Line>
              <Line narrow label={tx("Retention")}><Missing>Not collected yet</Missing></Line>
            </Lines>
            <span><SoonButton>{tx("Take a backup now")}</SoonButton></span>
          </Card>
          {!data.results.length ? <Quiet>{tx("No backup was reported yet.")}</Quiet> : (
            <Grid label={tx("Backups")} columns="grid-cols-[minmax(0,1.2fr)_90px_minmax(0,1fr)_90px]" heads={[tx("When"), tx("Size"), tx("Kind"), tx("Status")]}
              rows={data.results.map((run) => ({ key: `${run.kind}${run.stamp}`, cells: [
                when(run.stamp), run.size_bytes === null ? "—" : <Mono key="s" className="text-[12px]">{sizeOf(run.size_bytes)}</Mono>, tx(run.kind === "nightly" ? "Automatic · section" : "Before a deploy"),
                <StatusBadge key="t" dot tone={run.ok ? "ok" : "bad"}>{tx(run.ok ? "Done" : "Failed")}</StatusBadge>,
              ] }))} foot={<>{fill("Showing {n} of {total}.", { n: data.results.length, total: data.count })}<Pager page={data.page} more={data.page < data.pages} onPage={setPage} /></>} />
          )}
        </div>
      );
    }}</Read>
  );
}

/** Up to 24 columns: each is the mean of its share of the points, and a gap where nothing was reported. */
function columnsOf(values: (number | null)[], n = 24): (number | null)[] {
  const size = Math.max(1, Math.ceil(values.length / n));
  return Array.from({ length: Math.ceil(values.length / size) }, (_, index) => {
    const known = values.slice(index * size, (index + 1) * size).filter((value): value is number => value !== null);
    return known.length ? known.reduce((sum, value) => sum + value, 0) / known.length : null;
  });
}

function Chart({ title, values, unit, ticks }: { title: string; values: (number | null)[]; unit: "%" | "ms"; ticks: string[] }) {
  const fill = useFilledBoardText();
  const tx = useBoardText();
  const columns = columnsOf(values);
  const known = columns.filter((value): value is number => value !== null);
  const highest = Math.max(0, ...known);
  const top = unit === "%" ? (highest <= 45 ? 50 : 100) : Math.max(100, Math.ceil(highest / 100) * 100);
  const said = (value: number) => `${Math.round(value)}${unit === "%" ? "%" : " ms"}`;
  const last = known.at(-1);
  return (
    <section aria-label={title} className="flex min-w-0 flex-col gap-3.5 rounded-xl border border-line p-3.5">
      <h3 className="m-0 text-[14px] font-semibold text-t1">{title}</h3>
      {!known.length ? <p className="m-0 flex h-[112px] items-center justify-center text-[12.5px] text-t3">{tx("No data for this time.")}</p> : (
        <>
          <p className="sr-only">{fill("Now {now}, highest {high}.", { now: said(last!), high: said(highest) })}</p>
          <div aria-hidden="true" className="flex gap-2.5">
            <div className="relative h-[90px] w-[38px] flex-none">{[0, 50, 100].map((at) => <span key={at} className="absolute end-0 flex translate-y-1/2 leading-none" style={{ bottom: `${at}%` }}><Mono className="text-[11px] text-t3">{`${(top * at) / 100}${unit === "%" ? "%" : ""}`}</Mono></span>)}</div>
            <div className="flex min-w-0 flex-1 flex-col gap-2">
              <div className="relative h-[90px]">
                {[0, 50, 100].map((at) => <span key={at} className="absolute inset-x-0 h-px bg-line" style={{ bottom: `${at}%` }} />)}
                <div className="absolute inset-0 flex items-end gap-[3px]">{columns.map((value, index) => <span key={index} title={value === null ? undefined : said(value)} className="flex-1 rounded-t-[3px] bg-primary" style={{ height: value === null ? 0 : `${Math.min(100, Math.max(2, (100 * value) / top))}%` }} />)}</div>
              </div>
              <div className="flex justify-between">{ticks.map((tick, index) => <span key={index} className="text-[11px] text-t3">{tick}</span>)}</div>
            </div>
          </div>
        </>
      )}
    </section>
  );
}

/** Under a chart: Cairo's hour ("06") over a day, the weekday over a week, and "now" at the end. */
function ticksOf({ at, range }: ServerMetrics, language: "en" | "ar", now: string): string[] {
  const said = (value: string) => (range === "24h" ? formatClock(value).slice(0, 2) : formatLongDay(cairoDayOf(value), language).split(language === "ar" ? "،" : " ")[0]!);
  return [...[0, 0.25, 0.5, 0.75].flatMap((share) => at[Math.floor(at.length * share)] ?? []).map(said), now];
}

export function MonitoringTab({ id }: { id: string }) {
  const tx = useBoardText();
  const { language } = useT();
  const when = useWhen();
  const me = useMe();
  const [range, setRange] = useState<"24h" | "7d">("24h");
  const [page, setPage] = useState(1);
  const metrics = useGetServerMetricsQuery({ id, range }, { pollingInterval: 300_000 });
  const readsAlerts = alertReaders.some((key) => hasPermission(me, key));
  const alerts = useGetServerAlertsQuery({ id, page }, { skip: !readsAlerts });
  return (
    <div className="flex flex-col gap-5">
      <div className="flex flex-wrap items-center gap-3">
        <h2 className="m-0 text-[15px] font-semibold text-t1">{tx(range === "24h" ? "Last 24 hours" : "Last 7 days")}</h2>
        <span className="ms-auto flex flex-wrap items-center gap-2">
          <Button asChild variant="ghost" size="compact"><Link to={`/fleet/servers/${encodeURIComponent(id)}/status`}>{tx("All checks and alert limits")}</Link></Button>
          <SegmentedControl size="sm" className="[&>button]:h-[22px]" label={tx("Time")} value={range} onValueChange={(value) => setRange(value as "24h" | "7d")} options={[{ value: "24h", label: tx("24 hours") }, { value: "7d", label: tx("7 days") }]} />
        </span>
      </div>
      <Read query={metrics}>{(data) => {
        const ticks = ticksOf(data, language, tx("now"));
        return (
          <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-2 xl:grid-cols-4">
            <Chart title={tx("CPU")} unit="%" ticks={ticks} values={data.series.cpu_pct ?? []} />
            <Chart title={tx("RAM")} unit="%" ticks={ticks} values={data.series.mem_pct ?? []} />
            <Chart title={tx("Disk")} unit="%" ticks={ticks} values={data.series.disk_pct_max ?? []} />
            <Chart title={tx("Response time (ms)")} unit="ms" ticks={ticks} values={data.series.response_ms ?? []} />
          </div>
        );
      }}</Read>
      {readsAlerts && (
        <div className="flex flex-col gap-3">
          <h2 className="m-0 text-[15px] font-semibold text-t1">{tx("Alerts history")}</h2>
          <Read query={alerts}>{(data) => !data.results.length ? <Quiet>{tx("No alert was ever raised for this server.")}</Quiet> : (
            <Grid label={tx("Alerts history")} columns="grid-cols-[150px_minmax(0,1fr)_120px_140px]" heads={[tx("When"), tx("Alert"), tx("Status"), tx("Lasted")]}
              rows={data.results.map((alert) => ({ key: alert.id, cells: [
                when(alert.opened_at), <span key="a" className="text-[13.5px] text-t1">{ALERT_KIND_TITLES[alert.kind]?.[language] ?? alert.kind}</span>,
                <StatusBadge key="s" dot tone={alert.state === "resolved" ? "ok" : alert.severity === "critical" ? "bad" : "warn"}>{tx(alert.state === "resolved" ? "Resolved" : alert.state === "acknowledged" ? "Seen" : "Still open")}</StatusBadge>,
                lasted(alert.duration_s, language),
              ] }))} foot={data.pages > 1 ? <Pager page={data.page} more={data.page < data.pages} onPage={setPage} /> : undefined} />
          )}</Read>
        </div>
      )}
    </div>
  );
}

export function SecurityTab({ data }: { data: ServerPageData }) {
  const tx = useBoardText();
  const { language } = useT();
  const { security, certificate, server } = data;
  const days = certificateOf(certificate.days_left, language);
  return (
    <div className="grid grid-cols-1 items-start gap-5 md:grid-cols-2">
      <Card title={tx("Firewall")}><Lines>
        <Line narrow label={tx("Status")}><YesNo value={security.firewall_active} yes="On · state" no="Off · state" /></Line>
        <Line narrow label={tx("Open ports")}>{security.public_ports === null ? <Missing>Not reported</Missing> : security.public_ports.length ? <><Mono className="text-[12.5px] text-t2">{security.public_ports.join(" · ")}</Mono><span className="text-[13.5px] text-t3">{tx("for everyone")}</span></> : <Words>{tx("None")}</Words>}</Line>
        <Line narrow label={tx("SSH port")}><Missing>Not collected yet</Missing></Line>
        <Line narrow label={tx("Last changed")}><Missing>Not collected yet</Missing></Line>
      </Lines></Card>
      <Card title={tx("SSH and root")}><Lines>
        <Line narrow label={tx("Keys on the server")}><Missing>Not collected yet</Missing></Line>
        <Line narrow label={tx("Password login")}><Missing>Not collected yet</Missing></Line>
        <Line narrow label={tx("Root login")}><Missing>Not collected yet</Missing></Line>
        <Line narrow label={tx("Host key")}>{server.ssh_host_key_fingerprint ? <Mono className="whitespace-normal break-all text-[12px] text-t2">{server.ssh_host_key_fingerprint}</Mono> : <Missing />}</Line>
      </Lines></Card>
      <Card title={tx("Security updates")}><Lines>
        <Line narrow label={tx("Waiting to install")}>{security.updates_pending === null ? <Missing>Not reported</Missing> : <Words>{security.updates_pending}</Words>}</Line>
        <Line narrow label={tx("Restart needed")}><YesNo value={security.reboot_required} good={false} /></Line>
        <Line narrow label={tx("Automatic")}><Missing>Not collected yet</Missing></Line>
      </Lines></Card>
      <Card title={tx("Certificate")} action={<SoonButton size="compact">{tx("Renew now")}</SoonButton>}><Lines>
        <Line narrow label={tx("Domain")}>{certificate.domain ? <Mono className="whitespace-normal break-all text-[12.5px] text-t2">{certificate.domain}</Mono> : <Missing />}</Line>
        <Line narrow label={tx("Expires")}>{certificate.expires_at ? <><span className="text-[13px] text-t1">{formatInstantDayIn(certificate.expires_at, language)}</span><StatusBadge dot tone={days.tone === "none" ? "neutral" : days.tone}>{days.text}</StatusBadge></> : <Missing>Not checked yet</Missing>}</Line>
        <Line narrow label={tx("Renewal")}><YesNo value={certificate.renewal_timer_enabled} yes="By itself" no="Turned off" /></Line>
      </Lines></Card>
    </div>
  );
}

const CHIP: Record<string, [LucideIcon, string]> = {
  deploy: [Rocket, "bg-blue-tint text-primary-text"], access: [KeyRound, "bg-soft text-t2"], backup: [Archive, "bg-soft text-t2"], alert: [Bell, "bg-warn-tint text-warn-text"], other: [ServerIcon, "bg-soft text-t2"],
};
const NOT_A_PERSON: Record<string, string> = { system: "System", host: "Host", anonymous: "Anonymous" };

function ActivityLine({ item }: { item: ServerActivityItem }) {
  const { language } = useT();
  const tx = useBoardText();
  const when = useWhen();
  const [Icon, colour] = CHIP[item.code.startsWith("alert.") ? "alert" : item.category ?? "other"] ?? CHIP.other!;
  return (
    <li className="flex min-h-[54px] items-center gap-3.5 border-t border-line py-2 first:border-t-0">
      <span aria-hidden="true" className={cn("flex size-8 flex-none items-center justify-center rounded-[9px]", item.outcome === "refused" ? "bg-bad-tint text-bad" : colour)}><Icon strokeWidth={1.75} className="size-4" /></span>
      <span className="flex min-w-0 flex-col"><span className="text-[13.5px] leading-[1.6] text-t1">{activityLine(item, language)}</span>{item.actor && <span dir="auto" className="truncate text-[12px] text-t3">{NOT_A_PERSON[item.actor] ? tx(NOT_A_PERSON[item.actor]!) : item.actor}</span>}</span>
      <span className="ms-auto flex-none whitespace-nowrap text-[12px] text-t3">{when(item.at)}</span>
    </li>
  );
}

export function ActivityTab({ id }: { id: string }) {
  const tx = useBoardText();
  const [filter, setFilter] = useState<ActivityFilter>("all");
  const [page, setPage] = useState(1);
  const query = useGetServerActivityQuery({ id, filter, page });
  return (
    <div className="flex flex-col gap-5">
      <div className="flex flex-wrap items-center gap-3">
        <SegmentedControl size="sm" className="[&>button]:h-[22px]" label={tx("Filter")} value={filter} onValueChange={(value) => { setFilter(value as ActivityFilter); setPage(1); }}
          options={[{ value: "all", label: tx("All") }, { value: "deploy", label: tx("Deploys") }, { value: "access", label: tx("Access · control") }, { value: "backup", label: tx("Backups") }]} />
        <Button asChild variant="ghost" size="compact" className="ms-auto"><Link to="/audit">{tx("See full audit log")}</Link></Button>
      </div>
      <Read query={query}>{(data) => !data.results.length ? <Quiet>{tx("Nothing here yet.")}</Quiet> : (
        <>
          <ul className="m-0 flex list-none flex-col p-0">{data.results.map((item, index) => <ActivityLine key={`${item.at}${index}`} item={item} />)}</ul>
          <div className="flex items-center gap-3 text-[12.5px] text-t3">{data.ended_early && tx("Older events are in the audit log.")}<Pager page={data.page} more={data.has_more} onPage={setPage} /></div>
        </>
      )}</Read>
    </div>
  );
}

const DANGER = [
  ["Restart the server", "Everything on this server stops for about a minute and starts again. Students see an outage and any live lesson is cut. Nothing is lost.", "Restart server…"],
  ["Stop the server", "The platform goes fully offline until someone starts it again. Students cannot sign in or watch. The provider keeps billing for it while it is stopped.", "Stop server…"],
  ["Rebuild the server", "This wipes everything on the server and installs it again from scratch, then restores the latest backup. Anything after the last backup is lost.", "Rebuild server…"],
] as const;

/** The board's three actions, in their place; nothing in the panel can run them yet, so each says Soon. */
export function DangerTab() {
  const tx = useBoardText();
  return (
    <div className="flex flex-col rounded-xl border border-line">
      {DANGER.map(([name, text, button]) => (
        <section key={name} aria-label={tx(name)} className="flex flex-wrap items-start gap-4 border-t border-line p-[18px] first:border-t-0">
          <div className="flex min-w-[240px] flex-1 flex-col gap-[5px]"><h2 className="m-0 text-[14.5px] font-semibold text-t1">{tx(name)}</h2><p className="m-0 max-w-[640px] text-[13px] leading-[1.7] text-t2">{tx(text)}</p></div>
          <SoonButton className="border-bad text-bad">{tx(button)}</SoonButton>
        </section>
      ))}
    </div>
  );
}
