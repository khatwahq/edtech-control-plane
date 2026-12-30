import { lazy, Suspense, useState, type ReactNode } from "react";
import { Link } from "react-router";

import { QueryError } from "@/components/ui/query-error";
import { Skeleton } from "@/components/ui/skeleton";
import { StatusBadge } from "@/components/ui/status-badge";
import { RelativeDay, RelativeTime } from "@/components/ui/when";
import { useT } from "@/i18n";
import { ALERT_KIND_TITLES } from "@/i18n/alertKinds";
import { statusText } from "@/i18n/statusRows";
import { cairoToday, formatDayIn, formatRelativeDay } from "@/lib/datetime";
import { cn } from "@/lib/utils";
import { useBoardText, useFilledBoardText } from "@/pages/designV2/useBoardText";

import { AlertLimits } from "./AlertLimits";
import type { Series } from "./LineChartCard";
import { useCostText } from "./costText";
import { bytes, fileVersion, isStale, percent, PERIOD_LABELS, trim, worstBadge } from "./format";
import { CELL, Figure, HEAD, MaybeStale, Nothing, RangeSwitch, Section, StatusTable, Tile, ValueBadge, ValueRows } from "./parts";
import { RoutesTable } from "./RoutesTable";
import {
  type Badge, type ChartGroup, type ChartRange, type ServerStatus, type StatusTab, type ValueRow, useGetServerHistoryQuery,
} from "./statusApi";

const LineChartCard = lazy(() => import("./LineChartCard"));

interface PanelProps {
  tab: StatusTab;
  data: ServerStatus;
  poll: number;
  canEditLimits: boolean;
  seesCosts: boolean;
  seesDeployments: boolean;
}

/** One tab of the status page. */
export function TabPanel({ tab, data, poll, canEditLimits, seesCosts, seesDeployments }: PanelProps) {
  switch (tab) {
    case "overview": return <OverviewTab data={data} seesCosts={seesCosts} />;
    case "infrastructure": return <InfrastructureTab data={data} poll={poll} />;
    case "database": return <DatabaseTab data={data} poll={poll} />;
    case "app": return <AppTab data={data} poll={poll} />;
    case "errors": return <ErrorsTab data={data} poll={poll} />;
    case "security": return <RowsCard data={data} tab="security" title="Security" subtitle="Counts only: no address, no user name" />;
    case "backups": return <BackupsTab data={data} />;
    case "deploy": return <DeployTab data={data} seesDeployments={seesDeployments} />;
    case "jobs": return <RowsCard data={data} tab="jobs" title="Jobs and services" subtitle="Task queues, the scheduler, Redis, nginx and certificate renewal" />;
    case "runtime": return <RuntimeTab data={data} />;
    case "limits": return <AlertLimits serverId={data.server.id} canEdit={canEditLimits} />;
  }
}

function RowsCard({ data, tab, title, subtitle }: {
  data: ServerStatus;
  tab: Exclude<StatusTab, "limits">;
  title: string;
  subtitle?: string;
}) {
  const tx = useBoardText();
  const rows = data.tabs[tab];
  return (
    <Section id={`${tab}-values`} title={tx(`${title} · section`)} badge={worstBadge(rows)}
      subtitle={<>{subtitle ? `${tx(subtitle)} · ` : ""}{tx("last check")} <RelativeTime value={data.last_check} now={data.now} /></>}>
      <ValueRows rows={rows} now={data.now} label={tx(`${title} · section`)} state={data.state} />
    </Section>
  );
}

/** When the agent's last figures were measured, once they are old: the server is down, its agent silent or its report late. */
function agentOld(data: ServerStatus): { at: string | null } | null {
  const row = data.tabs.infrastructure.find((one) => one.source === "agent" && isStale(one, data.state));
  return row ? { at: row.checked_at } : null;
}

/** A table's sub-line; for old figures it opens with when they were measured, so they never read as current. */
function MeasuredLine({ old, now, children }: { old: { at: string | null } | null; now: string; children: ReactNode }) {
  const tx = useBoardText();
  return <>{old && <><span className="font-medium text-warn-text">{tx("as of · state")} <RelativeTime value={old.at} now={now} empty={tx("an unknown time")} /></span> · </>}{children}</>;
}

/** A plain table of the page (containers, disks, backups …), with its empty state. Headings are English board text. */
function DataTable({ label, headings, rows, empty, old = false }: { label: string; headings: string[]; rows: ReactNode[][]; empty: string; old?: boolean }) {
  const tx = useBoardText();
  if (!rows.length) return <Nothing>{tx(empty)}</Nothing>;
  return (
    <StatusTable label={tx(`${label} · section`)} head={headings.map((heading) => <th key={heading} role="columnheader" scope="col" className={HEAD}>{tx(heading)}</th>)}>
      {rows.map((cells, index) => (
        <tr role="row" key={index} data-stale={old || undefined} className={old ? "[&_*]:text-t3!" : undefined}>{cells.map((cell, column) => <td key={column} role="cell" data-label={tx(headings[column]!)} className={CELL}>{cell}</td>)}</tr>
      ))}
    </StatusTable>
  );
}

// --- charts ------------------------------------------------------------------------------------------------------

interface ChartSpec {
  title: string;
  lines: [key: string, label: string, colour: string][];
  format: (value: number) => string;
}

/** The "History" block of a tab: the range switch and its charts, read from the panel's stored samples and rollups. */
function History({ serverId, group, charts, poll }: { serverId: string; group: ChartGroup; charts: ChartSpec[]; poll: number }) {
  const tx = useBoardText();
  const [range, setRange] = useState<ChartRange>("24h");
  const history = useGetServerHistoryQuery({ id: serverId, range, group }, { pollingInterval: poll });
  const data = history.currentData;
  return (
    <section aria-labelledby={`${group}-history`} className="flex min-w-0 flex-col gap-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id={`${group}-history`} className="m-0 text-[15px] font-semibold text-t1">{tx("History · section")}</h2>
        <RangeSwitch value={range} onChange={setRange} />
      </div>
      {history.isError ? (
        <QueryError title={tx("Could not load the history")} error={history.error} retry={history.refetch} />
      ) : !data ? (
        <div role="status" aria-label={tx("Loading the history")} className="grid gap-4 lg:grid-cols-2">
          {charts.map((chart) => <Skeleton key={chart.title} className="h-72" />)}
        </div>
      ) : (
        <Suspense fallback={<Skeleton className="h-72" />}>
          <div className={cn("grid grid-cols-1 gap-4", charts.length > 1 && "lg:grid-cols-2")}>
            {charts.map((chart) => {
              const series: Series[] = chart.lines.map(([key, label, colour]) => ({ label: tx(label), colour, values: data.series[key] ?? [] }));
              return <LineChartCard key={chart.title} title={tx(chart.title)} at={data.at} series={series} range={range} format={chart.format} />;
            })}
          </div>
        </Suspense>
      )}
    </section>
  );
}

const pct = (value: number) => `${trim(value, 0)}%`;
const rate = (value: number) => `${bytes(value)}/s`;
const ms = (value: number) => `${trim(value, 0)} ms`;
const plain = (value: number) => trim(value, 2);

// --- the tabs ----------------------------------------------------------------------------------------------------

/** The day the server is renewed: in Arabic the day itself and how far it is, in English how far with the day on hover. */
function Renewal({ day, now }: { day: string | null; now: string }) {
  const { language } = useT();
  const today = cairoToday(new Date(now));
  if (language !== "ar" || !day) return <RelativeDay value={day} today={today} />;
  return <>{formatDayIn(day, "ar")} ({statusText(formatRelativeDay(day, today), "ar")})</>;
}

/** What an outage's first failing check is called: the three addresses the outside probe asks. */
const PROBE_LABELS: Record<string, string> = { api: "API", site: "Website · state", dashboard: "Dashboard · state" };

function OverviewTab({ data, seesCosts }: { data: ServerStatus; seesCosts: boolean }) {
  const costText = useCostText();
  const { language } = useT();
  const tx = useBoardText();
  const fill = useFilledBoardText();
  const server = data.server;
  const drift = server.drift;
  const reported = (name: string) => name === "ram_mb" ? `${trim(drift[name]!.reported / 1024, 1)} GB` : name === "disk_gb" ? `${trim(drift[name]!.reported, 1)} GB` : drift[name]!.reported;
  const mark = (name: string) => drift[name] ? (
    <span className="ms-2 inline-flex"><StatusBadge tone="warn">{fill("reported {value}", { value: reported(name) })}</StatusBadge></span>
  ) : null;
  const name = (value: string) => value ? <span dir="auto">{value}</span> : "—";
  const facts: [string, ReactNode][] = [
    ["Client", server.client_name ? name(server.client_name) : tx("None (inventory)")],
    ["Domain", server.domain ? <Figure className="whitespace-normal">{server.domain}</Figure> : "—"],
    ["Provider", name([server.provider, server.provider_ref].filter(Boolean).join(" · "))],
    ["Plan and region", name([server.plan, server.region].filter(Boolean).join(" · "))],
    ["Address · state", server.address ? <Figure>{server.address}</Figure> : "—"],
    ["vCPU", <><Figure>{server.vcpu ?? "—"}</Figure>{mark("vcpu")}</>],
    ["RAM", <><Figure>{server.ram_mb ? `${trim(server.ram_mb / 1024, 1)} GB` : "—"}</Figure>{mark("ram_mb")}</>],
    ["Disk", <><Figure>{server.disk_gb ? `${server.disk_gb} GB` : "—"}</Figure>{mark("disk_gb")}</>],
    ["Operating system", name(server.os)],
    ["Installed release", server.installed_release_tag ? <Figure>{server.installed_release_tag}</Figure> : tx("not recorded")],
    ["Host-key fingerprint", server.ssh_host_key_fingerprint ? <code dir="ltr" className="break-all font-mono text-[12px]">{server.ssh_host_key_fingerprint}</code> : tx("not recorded")],
    ["Renewal", <Renewal day={server.renewal_date} now={data.now} />],
  ];
  if (seesCosts) {
    const cost = server.cost;
    facts.push(["Cost", cost
      ? cost.period === "month"
        ? fill("{amount} a month", { amount: costText(cost.amount, cost.currency) })
        : fill(`{amount} billed ${PERIOD_LABELS[cost.period] ?? cost.period} ({monthly} a month)`, { amount: costText(cost.amount, cost.currency), monthly: costText(cost.monthly, cost.currency) })
      : tx("not recorded")]);
  }
  const uptime: [string, number | null][] = [["24 hours", data.uptime["24h"]], ["7 days", data.uptime["7d"]], ["30 days", data.uptime["30d"]], ["1 year", data.uptime["365d"]]];
  return (
    <div className="flex flex-col gap-4">
      <section aria-label={tx("Uptime")} className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {uptime.map(([label, value]) => (
          <Tile key={label} label={`${tx("Uptime")} · ${tx(label)}`} detail={tx("from the outside probe")}>
            <Figure className={cn("text-[22px] font-semibold leading-[1.3]", value !== null && value < 99 ? "text-bad" : "text-t1")}>
              {value === null ? "—" : `${trim(value, 3)} %`}
            </Figure>
          </Tile>
        ))}
      </section>
      <RowsCard data={data} tab="overview" title="Health checks" subtitle="The outside probe every minute, the agent's reports and the panel's records" />
      <div className="grid grid-cols-1 items-start gap-4 xl:grid-cols-2">
        <Section id="inventory" title={tx("Inventory")} subtitle={tx(Object.keys(drift).length ? "Marked: the reported value differs by more than 10 %" : "Entered by staff; reported values compared")}>
          <dl className="m-0 px-5 py-2 text-[13px]">
            {facts.map(([label, value]) => (
              <div key={label} className="flex gap-4 border-b border-line py-2.5 last:border-b-0">
                <dt className="w-32 shrink-0 text-t3 sm:w-40">{tx(label)}</dt>
                <dd className="m-0 min-w-0 flex-1 break-words text-t1">{value}</dd>
              </div>
            ))}
          </dl>
        </Section>
        <Section id="open-alerts" title={tx("Open alerts")} subtitle={tx("Worst first")} badge={data.alerts.some((a) => a.severity === "critical") ? "critical" : data.alerts.length ? "warning" : "healthy"}>
          {data.alerts.length ? (
            <ul aria-label={tx("Open alerts")} className="m-0 list-none divide-y divide-line p-0">
              {data.alerts.map((alert) => (
                <li key={alert.kind} className="flex items-start justify-between gap-3 px-5 py-3">
                  <div className="min-w-0">
                    <p dir="auto" className="m-0 break-words text-start text-[13.5px] text-t1">
                      {language === "ar" && Object.hasOwn(ALERT_KIND_TITLES, alert.kind) ? ALERT_KIND_TITLES[alert.kind]!.ar : alert.text}
                    </p>
                    <p className="m-0 mt-0.5 text-[12px] text-t3">{tx("opened")} <RelativeTime value={alert.opened_at} now={data.now} />{alert.acknowledged ? ` · ${tx("acknowledged · state")}` : ""}</p>
                  </div>
                  {alert.severity === "critical" || alert.severity === "warning" ? <ValueBadge badge={alert.severity} /> : <StatusBadge dot tone="neutral">{tx("info · state")}</StatusBadge>}
                </li>
              ))}
            </ul>
          ) : <Nothing>{tx("No open alerts.")}</Nothing>}
        </Section>
      </div>
      <Section id="outages" title={tx("Outages")} subtitle={tx("Seen by the outside probe: three failures in a row")}>
        <DataTable label="Outages" headings={["Started · state", "Ended · state", "Lasted", "First failing check"]} empty="No outage recorded."
          rows={data.outages.map((outage) => [
            <RelativeTime value={outage.started_at} now={data.now} />,
            outage.ended_at ? <RelativeTime value={outage.ended_at} now={data.now} /> : <ValueBadge badge="critical">{tx("still down")}</ValueBadge>,
            statusText(outage.seconds >= 3600 ? `${trim(outage.seconds / 3600, 1)} h` : `${Math.max(1, Math.round(outage.seconds / 60))} min`, language),
            tx(PROBE_LABELS[outage.probe] ?? outage.probe),
          ])} />
      </Section>
    </div>
  );
}

/** What a container's own state is called; anything Docker adds later is shown as it came. */
const CONTAINER_STATES: Record<string, string> = { running: "running", exited: "stopped", restarting: "restarting", paused: "paused", created: "not started", dead: "dead" };

function InfrastructureTab({ data, poll }: { data: ServerStatus; poll: number }) {
  const { language } = useT();
  const tx = useBoardText();
  const old = agentOld(data);
  const containerState = (state: string, health: string) => {
    const word = state === "running" && health === "unhealthy" ? "unhealthy" : CONTAINER_STATES[state];
    return word ? tx(`${word} · state`) : state;
  };
  return (
    <div className="flex flex-col gap-4">
      <RowsCard data={data} tab="infrastructure" title="Infrastructure: server and containers" />
      <Section id="containers" title={tx("Containers")} subtitle={<MeasuredLine old={old} now={data.now}>{tx("State and resources of the platform's containers")}</MeasuredLine>}>
        <DataTable old={Boolean(old)} label="Containers" headings={["Container", "State · state", "CPU", "Memory", "Restarts (24 h)", "Up since", "Image"]}
          empty="No container reported."
          rows={data.containers.map((c) => {
            const badge: Badge = old ? "stale" : c.state !== "running" ? "critical" : c.health === "unhealthy" ? "warning" : "healthy";
            return [
              <Figure className="font-medium">{c.name}</Figure>,
              <ValueBadge badge={badge}>{containerState(c.state, c.health)}</ValueBadge>,
              <Figure>{percent(c.cpu_pct)}</Figure>,
              <span className="whitespace-nowrap tabular-nums">{statusText(`${bytes(c.mem_used)} of ${bytes(c.mem_limit)}`, language)}</span>,
              <Figure>{c.restarts_24h ?? "—"}</Figure>,
              <RelativeTime value={c.started_at} now={data.now} empty="—" />,
              <Figure className="font-mono text-[12px] text-t3">{c.image}</Figure>,
            ];
          })} />
      </Section>
      <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-2">
        <Section id="disks" title={tx("Disks")} subtitle={<MeasuredLine old={old} now={data.now}>{tx("Every mount the agent reports")}</MeasuredLine>}>
          <DataTable old={Boolean(old)} label="Disks" headings={["Mount", "Used", "Size", "Inodes"]} empty="No disk reported."
            rows={data.mounts.map((m) => [
              <Figure>{m.path}</Figure>,
              <Figure>{m.used !== null && m.total ? `${bytes(m.used)} (${trim((100 * m.used) / m.total, 1)} %)` : "—"}</Figure>,
              <Figure>{bytes(m.total)}</Figure>,
              <Figure>{m.inodes_used !== null && m.inodes_total ? `${trim((100 * m.inodes_used) / m.inodes_total, 1)} %` : "—"}</Figure>,
            ])} />
        </Section>
        <Section id="network" title={tx("Network interfaces")} subtitle={<MeasuredLine old={old} now={data.now}>{tx("Active interfaces together, since the last report")}</MeasuredLine>}>
          <DataTable old={Boolean(old)} label="Network interfaces" headings={["Interfaces", "In · state", "Out · state", "Errors · section", "Drops"]} empty="No network figures reported."
            rows={data.network.map((n) => [
              <span dir="auto">{tx(n.name)}</span>, <Figure>{bytes(n.rx_bps)}/s</Figure>, <Figure>{bytes(n.tx_bps)}/s</Figure>, <Figure>{n.errors ?? "—"}</Figure>, <Figure>{n.drops ?? "—"}</Figure>,
            ])} />
        </Section>
      </div>
      <History serverId={data.server.id} group="infrastructure" poll={poll} charts={[
        { title: "CPU, memory and disk (%)", format: pct, lines: [["cpu_pct", "CPU", "chart-5"], ["mem_pct", "Memory", "chart-1"], ["disk_pct_max", "Disk", "neutral-dot"]] },
        { title: "Load", format: plain, lines: [["load1", "1 min · state", "chart-5"], ["load5", "5 min · state", "chart-1"], ["load15", "15 min · state", "neutral-dot"]] },
        { title: "Disk read and write", format: rate, lines: [["disk_read_bps", "Read · state", "chart-5"], ["disk_write_bps", "Write · state", "chart-1"]] },
        { title: "Network traffic", format: rate, lines: [["net_rx_bps", "In · state", "chart-5"], ["net_tx_bps", "Out · state", "chart-1"]] },
      ]} />
    </div>
  );
}

function DatabaseTab({ data, poll }: { data: ServerStatus; poll: number }) {
  return (
    <div className="flex flex-col gap-4">
      <RowsCard data={data} tab="database" title="Database health" />
      <History serverId={data.server.id} group="database" poll={poll} charts={[
        { title: "Open connections", format: plain, lines: [["db_conn_used", "Open connections", "chart-5"]] },
        { title: "Active queries", format: plain, lines: [["db_active", "Active queries", "chart-1"]] },
        { title: "Cache hit ratio", format: pct, lines: [["db_cache_hit_pct", "Cache hit ratio", "chart-1"]] },
        { title: "Database size", format: (value) => bytes(value), lines: [["db_size", "Database size", "chart-5"]] },
      ]} />
    </div>
  );
}

function AppTab({ data, poll }: { data: ServerStatus; poll: number }) {
  const { language } = useT();
  const tx = useBoardText();
  const values = Object.fromEntries(data.tabs.app.map((row) => [row.key, row]));
  const tiles: [string, ValueRow | undefined][] = [
    ["Requests / min", values.app_rpm],
    ["Mean", values.app_mean],
    ["p95", values.app_p95],
    ["Active sessions", values.app_sessions],
  ];
  return (
    <div className="flex flex-col gap-4">
      <section aria-label={tx("Requests now")} className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {tiles.map(([label, row]) => (
          <Tile key={label} label={tx(label)}>
            <MaybeStale stale={!!row && isStale(row, data.state)} at={row?.checked_at ?? null} now={data.now}
              className="text-[22px] font-semibold leading-[1.3] tabular-nums text-t1">
              <span dir="auto">{row ? statusText(row.value, language) : "—"}</span>
            </MaybeStale>
          </Tile>
        ))}
      </section>
      <RowsCard data={data} tab="app" title="App performance" subtitle="Request metrics of the last hour" />
      <History serverId={data.server.id} group="app" poll={poll} charts={[
        { title: "Requests per minute", format: plain, lines: [["app_rpm", "Requests", "chart-5"]] },
        { title: "Response time", format: ms, lines: [["app_p50_ms", "p50 · rule", "neutral-dot"], ["app_p95_ms", "p95 · rule", "chart-5"], ["app_p99_ms", "p99 · rule", "chart-1"]] },
      ]} />
      <RoutesTable serverId={data.server.id} poll={poll} />
    </div>
  );
}

function ErrorsTab({ data, poll }: { data: ServerStatus; poll: number }) {
  const tx = useBoardText();
  const old = agentOld(data);
  return (
    <div className="flex flex-col gap-4">
      <RowsCard data={data} tab="errors" title="Errors" />
      <History serverId={data.server.id} group="errors" poll={poll} charts={[
        { title: "Errors and stopped requests", format: plain, lines: [["app_5xx", "5xx", "chart-1"], ["app_4xx", "4xx", "chart-5"], ["timeouts_cancelled", "Timeout / cancelled", "neutral-dot"]] },
      ]} />
      <Section id="server-errors" title={tx("Latest server errors")} subtitle={<MeasuredLine old={old} now={data.now}>{tx("Route, status and exception class only: no message, data or user")}</MeasuredLine>}>
        <DataTable old={Boolean(old)} label="Latest server errors" headings={["Route", "Status · state", "Exception", "Count (last hour)"]} empty="No server errors in this period"
          rows={data.errors.map((error) => [
            <Figure className="font-mono text-[12px]">{error.route}</Figure>,
            <Figure className="font-semibold text-bad">{error.status}</Figure>,
            <Figure>{error.exception ?? "—"}</Figure>,
            <Figure>{error.count ?? "—"}</Figure>,
          ])} />
      </Section>
    </div>
  );
}

const RUN_KINDS: Record<string, string> = { nightly: "Nightly", predeploy: "Pre-deploy", offsite: "Off-site" };

function BackupsTab({ data }: { data: ServerStatus }) {
  const tx = useBoardText();
  return (
    <div className="flex flex-col gap-4">
      <RowsCard data={data} tab="backups" title="Backups" subtitle="Reported by the agent from the backup scripts' status file" />
      <Section id="backup-runs" title={tx("Backup runs")} subtitle={tx("The last 30 runs, newest first")}>
        <DataTable label="Backup runs" headings={["Kind", "When", "Result · state", "Size", "Dump entries"]} empty="No backup reported yet."
          rows={data.backups.map((run) => [
            RUN_KINDS[run.kind] ? tx(`${RUN_KINDS[run.kind]} · state`) : run.kind,
            <RelativeTime value={run.stamp} now={data.now} />,
            <ValueBadge badge={run.ok ? "healthy" : "critical"}>{tx(run.ok ? "succeeded · state" : "failed · state")}</ValueBadge>,
            <Figure>{bytes(run.size)}</Figure>,
            <Figure>{run.dump_entries ?? "—"}</Figure>,
          ])} />
      </Section>
    </div>
  );
}

function DeployTab({ data, seesDeployments }: { data: ServerStatus; seesDeployments: boolean }) {
  const { language } = useT();
  const tx = useBoardText();
  const fill = useFilledBoardText();
  const features = data.release.features;
  const days = features?.days_left ?? null;
  return (
    <div className="flex flex-col gap-4">
      <RowsCard data={data} tab="deploy" title="Deploy" subtitle="What runs on the server against the panel's record" />
      <div className="grid grid-cols-1 items-start gap-4 lg:grid-cols-2">
        <Section id="digests" title={tx("Image digests")} subtitle={tx("As the server reports them")}>
          <DataTable label="Image digests" headings={["Image", "Digest"]} empty="No image reported."
            rows={data.release.images.map((image) => [
              <Figure>{image.name}</Figure>,
              <code dir="ltr" className="block w-[20rem] max-w-full whitespace-normal break-all text-start font-mono text-[12px] text-t2">{image.digest || "—"}</code>,
            ])} />
        </Section>
        <Section id="features" title={tx("Features file")}
          subtitle={features ? `${fill("Version {version}", { version: features.version ? fileVersion(features.version, language) : "—" })} · ${days !== null && days < 0 ? tx("expired · state") : statusText(`${days ?? "—"} days left`, language)}` : tx("Not reported")}>
          {features?.keys.length ? (
            <ul aria-label={tx("Enabled features")} className="m-0 flex list-none flex-wrap gap-2 px-5 py-4">
              {features.keys.map((key) => <li key={key} className="inline-flex"><StatusBadge mono>{key}</StatusBadge></li>)}
            </ul>
          ) : <Nothing>{tx("No feature enabled.")}</Nothing>}
        </Section>
      </div>
      {seesDeployments && (
        <p className="m-0 text-[13px] text-t3">
          {tx("Every deployment, with its steps and result, is on the Deployments page.")}{" "}
          <Link to="/deployments" className="text-primary-text hover:underline">{tx("Open deployments")}</Link>
        </p>
      )}
    </div>
  );
}

function RuntimeTab({ data }: { data: ServerStatus }) {
  const tx = useBoardText();
  return (
    <div className="flex flex-col gap-4">
      <RowsCard data={data} tab="runtime" title="Runtime" subtitle="The agent, the clock and maintenance" />
      <Section id="maintenance-windows" title={tx("Maintenance windows")} subtitle={tx("Alerts are muted inside a window (never a failed backup or the features file)")}>
        <DataTable label="Maintenance windows" headings={["Started · state", "Planned end", "Ended · state", "Reason"]} empty="No maintenance window recorded."
          rows={data.maintenance.map((window) => [
            <RelativeTime value={window.started_at} now={data.now} />,
            <RelativeTime value={window.planned_end} now={data.now} />,
            window.ended_at
              ? <><RelativeTime value={window.ended_at} now={data.now} />{window.ended_by_system ? ` ${tx("(at its planned end)")}` : ""}</>
              : <ValueBadge badge="muted">{tx("open now")}</ValueBadge>,
            <span className="block min-w-[12rem] max-w-[28rem] whitespace-normal text-start"><bdi>{window.reason}</bdi></span>,
          ])} />
      </Section>
    </div>
  );
}
