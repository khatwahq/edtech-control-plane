import {
  Activity, Archive, Boxes, Bug, Clock, Database, Gauge, HardDrive, Inbox, ListChecks, Network, PackageCheck,
  Rocket, Server as ServerIcon, ShieldCheck, Siren, Timer, Wrench, Zap, type LucideIcon,
} from "lucide-react";
import { lazy, Suspense, useState, type ReactNode } from "react";

import { EmptyState } from "@/components/ui/empty-state";
import { QueryError } from "@/components/ui/query-error";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { RelativeDay, RelativeTime } from "@/components/ui/when";
import { cairoToday } from "@/lib/datetime";
import { cn } from "@/lib/utils";

import { AlertLimits } from "./AlertLimits";
import type { Series } from "./LineChartCard";
import { bytes, isStale, money, percent, PERIOD_LABELS, trim, worstBadge } from "./format";
import { MaybeStale, RangeSwitch, Section, ValueBadge, ValueRows } from "./parts";
import { RoutesTable } from "./RoutesTable";
import {
  type ChartGroup, type ChartRange, type ServerStatus, type StatusTab, type ValueRow, useGetServerHistoryQuery,
} from "./statusApi";

const LineChartCard = lazy(() => import("./LineChartCard"));

interface PanelProps {
  tab: StatusTab;
  data: ServerStatus;
  poll: number;
  canEditLimits: boolean;
  seesCosts: boolean;
}

/** One tab of the status page. */
export function TabPanel({ tab, data, poll, canEditLimits, seesCosts }: PanelProps) {
  switch (tab) {
    case "overview": return <OverviewTab data={data} seesCosts={seesCosts} />;
    case "infrastructure": return <InfrastructureTab data={data} poll={poll} />;
    case "database": return <DatabaseTab data={data} poll={poll} />;
    case "app": return <AppTab data={data} poll={poll} />;
    case "errors": return <ErrorsTab data={data} poll={poll} />;
    case "security": return <RowsCard data={data} tab="security" icon={ShieldCheck} title="Security" subtitle="Counts only: no address, no user name" />;
    case "backups": return <BackupsTab data={data} />;
    case "deploy": return <DeployTab data={data} />;
    case "jobs": return <RowsCard data={data} tab="jobs" icon={ListChecks} title="Jobs and services" subtitle="Task queues, the scheduler, Redis, nginx and certificate renewal" />;
    case "runtime": return <RuntimeTab data={data} />;
    case "limits": return <AlertLimits serverId={data.server.id} canEdit={canEditLimits} />;
  }
}

function RowsCard({ data, tab, icon, title, subtitle, rows }: {
  data: ServerStatus;
  tab: Exclude<StatusTab, "limits">;
  icon: LucideIcon;
  title: string;
  subtitle?: string;
  rows?: ValueRow[];
}) {
  const shown = rows ?? data.tabs[tab];
  return (
    <Section id={`${tab}-values`} icon={icon} title={title} badge={worstBadge(shown)}
      subtitle={<>{subtitle ? `${subtitle} · ` : ""}last check <RelativeTime value={data.last_check} now={data.now} /></>}>
      <ValueRows rows={shown} now={data.now} label={title} state={data.state} />
    </Section>
  );
}

/** A plain table of the page (containers, disks, backups …), with its empty state. */
function DataTable({ label, headings, rows, empty }: { label: string; headings: string[]; rows: ReactNode[][]; empty: string }) {
  if (!rows.length) return <p className="px-5 py-6 text-center text-sm text-ui-ink-muted">{empty}</p>;
  return (
    <div className="overflow-x-auto">
      <Table aria-label={label}>
        <TableHeader className="bg-ui-sunken">
          <TableRow>{headings.map((heading) => <TableHead key={heading} scope="col">{heading}</TableHead>)}</TableRow>
        </TableHeader>
        <TableBody>
          {rows.map((cells, index) => (
            <TableRow key={index}>{cells.map((cell, column) => <TableCell key={column}>{cell}</TableCell>)}</TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  );
}

// --- charts ------------------------------------------------------------------------------------------------------

interface ChartSpec {
  title: string;
  icon: LucideIcon;
  lines: [key: string, label: string, colour: string][];
  format: (value: number) => string;
}

/** The "History" block of a tab: the range switch and its charts, read from the panel's stored samples and rollups. */
function History({ serverId, group, charts, poll }: { serverId: string; group: ChartGroup; charts: ChartSpec[]; poll: number }) {
  const [range, setRange] = useState<ChartRange>("24h");
  const history = useGetServerHistoryQuery({ id: serverId, range, group }, { pollingInterval: poll });
  const data = history.currentData;
  return (
    <section aria-labelledby={`${group}-history`} className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 id={`${group}-history`} className="text-lg font-semibold text-ui-ink">History</h2>
        <RangeSwitch value={range} onChange={setRange} />
      </div>
      {history.isError ? (
        <QueryError title="Could not load the history" error={history.error} retry={history.refetch} />
      ) : !data ? (
        <div role="status" aria-label="Loading the history" className="grid gap-4 lg:grid-cols-2">
          {charts.map((chart) => <div key={chart.title} className="h-72 animate-pulse rounded-xl bg-ui-sunken" />)}
        </div>
      ) : (
        <Suspense fallback={<div className="h-72 animate-pulse rounded-xl bg-ui-sunken" />}>
          <div className={cn("grid gap-4", charts.length > 1 && "lg:grid-cols-2")}>
            {charts.map((chart) => {
              const series: Series[] = chart.lines.map(([key, label, colour]) => ({ label, colour, values: data.series[key] ?? [] }));
              return <LineChartCard key={chart.title} title={chart.title} icon={chart.icon} at={data.at} series={series} range={range} format={chart.format} />;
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

function OverviewTab({ data, seesCosts }: { data: ServerStatus; seesCosts: boolean }) {
  const server = data.server;
  const drift = server.drift;
  const mark = (name: string) => drift[name] ? (
    <span className="ms-2 rounded-lg border border-ui-warn/30 bg-ui-warn-bg px-2 py-0.5 text-xs font-medium text-ui-warn">
      reported {drift[name].reported}
    </span>
  ) : null;
  const facts: [string, ReactNode][] = [
    ["Client", server.client_name ?? "None (inventory)"],
    ["Domain", server.domain ? <span dir="ltr">{server.domain}</span> : "—"],
    ["Provider", [server.provider, server.provider_ref].filter(Boolean).join(" · ") || "—"],
    ["Plan and region", [server.plan, server.region].filter(Boolean).join(" · ") || "—"],
    ["Address", server.address ? <span dir="ltr">{server.address}</span> : "—"],
    ["vCPU", <>{server.vcpu ?? "—"}{mark("vcpu")}</>],
    ["RAM", <>{server.ram_mb ? `${trim(server.ram_mb / 1024, 1)} GB` : "—"}{mark("ram_mb")}</>],
    ["Disk", <>{server.disk_gb ? `${server.disk_gb} GB` : "—"}{mark("disk_gb")}</>],
    ["Operating system", server.os || "—"],
    ["Installed release", server.installed_release_tag ?? "not recorded"],
    ["Host-key fingerprint", server.ssh_host_key_fingerprint ? <code dir="ltr" className="break-all text-xs">{server.ssh_host_key_fingerprint}</code> : "not recorded"],
    ["Renewal", <RelativeDay value={server.renewal_date} today={cairoToday(new Date(data.now))} />],
  ];
  if (seesCosts) {
    const cost = server.cost;
    facts.push(["Cost", cost
      ? cost.period === "month"
        ? `${money(cost.amount, cost.currency)} a month`
        : `${money(cost.amount, cost.currency)} billed ${PERIOD_LABELS[cost.period] ?? cost.period} (${money(cost.monthly, cost.currency)} a month)`
      : "not recorded"]);
  }
  const uptime: [string, number | null][] = [["24 hours", data.uptime["24h"]], ["7 days", data.uptime["7d"]], ["30 days", data.uptime["30d"]], ["1 year", data.uptime["365d"]]];
  return (
    <div className="space-y-4">
      <RowsCard data={data} tab="overview" icon={Activity} title="Health checks" subtitle="The outside probe every minute, the agent's reports and the panel's records" />
      <section aria-label="Uptime" className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {uptime.map(([label, value]) => (
          <div key={label} className="rounded-2xl border border-ui-line bg-ui-card p-4 shadow-sm">
            <p className="text-xs font-medium uppercase tracking-wide text-ui-ink-muted">Uptime · {label}</p>
            <p className={cn("mt-1 text-2xl font-semibold tabular-nums", value !== null && value < 99 ? "text-ui-bad" : "text-ui-ink")}>
              {value === null ? "—" : `${trim(value, 3)} %`}
            </p>
            <p className="text-xs text-ui-ink-muted">from the outside probe</p>
          </div>
        ))}
      </section>
      <div className="grid gap-4 xl:grid-cols-2">
        <Section id="inventory" icon={ServerIcon} title="Inventory" subtitle={Object.keys(drift).length ? "Marked: the reported value differs by more than 10 %" : "Entered by staff; reported values compared"}>
          <dl className="grid grid-cols-1 gap-x-6 px-5 py-3 text-sm sm:grid-cols-2">
            {facts.map(([label, value]) => (
              <div key={label} className="flex justify-between gap-3 border-b border-ui-line py-2 last:border-b-0">
                <dt className="text-ui-ink-muted">{label}</dt>
                <dd className="text-right text-ui-ink break-words">{value}</dd>
              </div>
            ))}
          </dl>
        </Section>
        <Section id="open-alerts" icon={Siren} title="Open alerts" subtitle="Worst first" badge={data.alerts.some((a) => a.severity === "critical") ? "critical" : data.alerts.length ? "warning" : "healthy"}>
          {data.alerts.length ? (
            <ul aria-label="Open alerts" className="divide-y divide-ui-line">
              {data.alerts.map((alert) => (
                <li key={alert.kind} className="flex items-start justify-between gap-3 px-5 py-3">
                  <div className="min-w-0">
                    <p className="text-sm text-ui-ink break-words">{alert.text}</p>
                    <p className="text-xs text-ui-ink-muted">{alert.kind} · opened <RelativeTime value={alert.opened_at} now={data.now} />{alert.acknowledged ? " · acknowledged" : ""}</p>
                  </div>
                  <ValueBadge badge={alert.severity === "critical" ? "critical" : alert.severity === "warning" ? "warning" : "muted"} />
                </li>
              ))}
            </ul>
          ) : <p className="px-5 py-6 text-center text-sm text-ui-ink-muted">No open alerts.</p>}
        </Section>
      </div>
      <Section id="outages" icon={Timer} title="Outages" subtitle="Seen by the outside probe: three failures in a row">
        <DataTable label="Outages" headings={["Started", "Ended", "Lasted", "First failing check"]} empty="No outage recorded."
          rows={data.outages.map((outage) => [
            <RelativeTime value={outage.started_at} now={data.now} />,
            outage.ended_at ? <RelativeTime value={outage.ended_at} now={data.now} /> : <ValueBadge badge="critical" />,
            outage.seconds >= 3600 ? `${trim(outage.seconds / 3600, 1)} h` : `${Math.max(1, Math.round(outage.seconds / 60))} min`,
            outage.probe,
          ])} />
      </Section>
    </div>
  );
}

function InfrastructureTab({ data, poll }: { data: ServerStatus; poll: number }) {
  return (
    <div className="space-y-4">
      <RowsCard data={data} tab="infrastructure" icon={ServerIcon} title="Infrastructure: server and containers" />
      <Section id="containers" icon={Boxes} title="Containers" subtitle="State and resources of the platform's containers">
        <DataTable label="Containers" headings={["Container", "State", "CPU", "Memory", "Restarts (24 h)", "Up since", "Image"]}
          empty="No container reported."
          rows={data.containers.map((c) => [
            <span className="font-medium text-ui-ink" dir="ltr">{c.name}</span>,
            <ValueBadge badge={c.state !== "running" ? "critical" : c.health === "unhealthy" ? "warning" : "healthy"}
              className="capitalize" />,
            percent(c.cpu_pct),
            `${bytes(c.mem_used)} of ${bytes(c.mem_limit)}`,
            `${c.restarts_24h ?? "—"}`,
            <RelativeTime value={c.started_at} now={data.now} empty="—" />,
            <span className="text-xs text-ui-ink-muted" dir="ltr">{c.image}</span>,
          ])} />
      </Section>
      <div className="grid gap-4 lg:grid-cols-2">
        <Section id="disks" icon={HardDrive} title="Disks" subtitle="Every mount the agent reports">
          <DataTable label="Disks" headings={["Mount", "Used", "Size", "Inodes"]} empty="No disk reported."
            rows={data.mounts.map((m) => [
              <span dir="ltr">{m.path}</span>,
              m.used !== null && m.total ? `${bytes(m.used)} (${trim((100 * m.used) / m.total, 1)} %)` : "—",
              bytes(m.total),
              m.inodes_used !== null && m.inodes_total ? `${trim((100 * m.inodes_used) / m.inodes_total, 1)} %` : "—",
            ])} />
        </Section>
        <Section id="network" icon={Network} title="Network interfaces" subtitle="Active interfaces together, since the last report">
          <DataTable label="Network interfaces" headings={["Interfaces", "In", "Out", "Errors", "Drops"]} empty="No network figures reported."
            rows={data.network.map((n) => [n.name, `${bytes(n.rx_bps)}/s`, `${bytes(n.tx_bps)}/s`, `${n.errors ?? "—"}`, `${n.drops ?? "—"}`])} />
        </Section>
      </div>
      <History serverId={data.server.id} group="infrastructure" poll={poll} charts={[
        { title: "CPU, memory and disk (%)", icon: Gauge, format: pct, lines: [["cpu_pct", "CPU", "chart-5"], ["mem_pct", "Memory", "chart-1"], ["disk_pct_max", "Disk", "chart-3"]] },
        { title: "Load", icon: Activity, format: plain, lines: [["load1", "1 min", "chart-5"], ["load5", "5 min", "chart-1"], ["load15", "15 min", "chart-3"]] },
        { title: "Disk read and write", icon: HardDrive, format: rate, lines: [["disk_read_bps", "Read", "chart-5"], ["disk_write_bps", "Write", "chart-1"]] },
        { title: "Network traffic", icon: Network, format: rate, lines: [["net_rx_bps", "In", "chart-5"], ["net_tx_bps", "Out", "chart-1"]] },
      ]} />
    </div>
  );
}

function DatabaseTab({ data, poll }: { data: ServerStatus; poll: number }) {
  return (
    <div className="space-y-4">
      <RowsCard data={data} tab="database" icon={Database} title="Database health" />
      <History serverId={data.server.id} group="database" poll={poll} charts={[
        { title: "Open connections", icon: Database, format: plain, lines: [["db_conn_used", "Open", "chart-5"]] },
        { title: "Active queries", icon: Activity, format: plain, lines: [["db_active", "Active", "chart-1"]] },
        { title: "Cache hit ratio", icon: Gauge, format: pct, lines: [["db_cache_hit_pct", "Cache hit", "chart-3"]] },
        { title: "Database size", icon: HardDrive, format: (value) => bytes(value), lines: [["db_size", "Size", "chart-5"]] },
      ]} />
    </div>
  );
}

function AppTab({ data, poll }: { data: ServerStatus; poll: number }) {
  const values = Object.fromEntries(data.tabs.app.map((row) => [row.key, row]));
  const p95 = data.tabs.app.find((row) => row.key === "app_p95");
  const tiles: [string, ValueRow | undefined][] = [
    ["Requests / min", values.app_rpm],
    ["Mean", values.app_mean],
    ["p95", p95],
    ["Active sessions", values.app_sessions],
  ];
  return (
    <div className="space-y-4">
      <RowsCard data={data} tab="app" icon={Zap} title="App performance" subtitle="Request metrics of the last hour" />
      <section aria-label="Requests now" className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        {tiles.map(([label, row]) => (
          <div key={label} className="rounded-2xl border border-ui-line bg-ui-card p-4 shadow-sm">
            <p className="text-xs font-medium uppercase tracking-wide text-ui-ink-muted">{label}</p>
            <div className="mt-1">
              <MaybeStale stale={!!row && isStale(row, data.state)} at={row?.checked_at ?? null} now={data.now}
                className="text-xl font-semibold text-ui-ink tabular-nums">
                <span dir="ltr">{row?.value ?? "—"}</span>
              </MaybeStale>
            </div>
          </div>
        ))}
      </section>
      <History serverId={data.server.id} group="app" poll={poll} charts={[
        { title: "Requests per minute", icon: Activity, format: plain, lines: [["app_rpm", "Requests", "chart-5"]] },
        { title: "Response time", icon: Clock, format: ms, lines: [["app_p50_ms", "p50", "chart-3"], ["app_p95_ms", "p95", "chart-5"], ["app_p99_ms", "p99", "chart-1"]] },
      ]} />
      <RoutesTable serverId={data.server.id} poll={poll} />
    </div>
  );
}

function ErrorsTab({ data, poll }: { data: ServerStatus; poll: number }) {
  return (
    <div className="space-y-4">
      <RowsCard data={data} tab="errors" icon={Bug} title="Errors" />
      <History serverId={data.server.id} group="errors" poll={poll} charts={[
        { title: "Errors and stopped requests", icon: AlertIcon, format: plain, lines: [["app_5xx", "5xx", "chart-1"], ["app_4xx", "4xx", "chart-5"], ["timeouts_cancelled", "Timeout / cancelled", "chart-3"]] },
      ]} />
      <Section id="server-errors" icon={ListChecks} title="Latest server errors" subtitle="Route, status and exception class only: no message, data or user">
        {data.errors.length ? (
          <DataTable label="Latest server errors" headings={["Route", "Status", "Exception", "Count (last hour)"]} empty=""
            rows={data.errors.map((error) => [
              <span className="font-mono text-xs" dir="ltr">{error.route}</span>,
              <span className="font-semibold text-ui-bad">{error.status}</span>,
              error.exception ?? "—",
              `${error.count ?? "—"}`,
            ])} />
        ) : (
          <div className="p-5"><EmptyState icon={Inbox} title="No server errors in this period" /></div>
        )}
      </Section>
    </div>
  );
}

const AlertIcon = Siren;

function BackupsTab({ data }: { data: ServerStatus }) {
  return (
    <div className="space-y-4">
      <RowsCard data={data} tab="backups" icon={Archive} title="Backups" subtitle="Reported by the agent from the backup scripts' status file" />
      <Section id="backup-runs" icon={Archive} title="Backup runs" subtitle="The last 30 runs, newest first">
        <DataTable label="Backup runs" headings={["Kind", "When", "Result", "Size", "Dump entries"]} empty="No backup reported yet."
          rows={data.backups.map((run) => [
            <span className="capitalize">{run.kind === "predeploy" ? "pre-deploy" : run.kind === "offsite" ? "off-site" : run.kind}</span>,
            <RelativeTime value={run.stamp} now={data.now} />,
            <ValueBadge badge={run.ok ? "healthy" : "critical"} />,
            bytes(run.size),
            `${run.dump_entries ?? "—"}`,
          ])} />
      </Section>
    </div>
  );
}

function DeployTab({ data }: { data: ServerStatus }) {
  const features = data.release.features;
  return (
    <div className="space-y-4">
      <RowsCard data={data} tab="deploy" icon={Rocket} title="Deploy" subtitle="What runs on the server against the panel's record" />
      <div className="grid gap-4 lg:grid-cols-2">
        <Section id="digests" icon={PackageCheck} title="Image digests" subtitle="As the server reports them">
          <DataTable label="Image digests" headings={["Image", "Digest"]} empty="No image reported."
            rows={data.release.images.map((image) => [
              <span className="text-xs" dir="ltr">{image.name}</span>,
              <code className="break-all text-xs text-ui-ink-soft" dir="ltr">{image.digest || "—"}</code>,
            ])} />
        </Section>
        <Section id="features" icon={ListChecks} title="Features file" subtitle={features ? `Version ${features.version ?? "—"} · ${features.days_left ?? "—"} days left` : "Not reported"}>
          {features?.keys.length ? (
            <ul aria-label="Enabled features" className="flex flex-wrap gap-2 px-5 py-4">
              {features.keys.map((key) => <li key={key} className="rounded-lg border border-ui-line bg-ui-tint-primary px-2.5 py-0.5 text-xs text-ui-primary-ink">{key}</li>)}
            </ul>
          ) : <p className="px-5 py-6 text-center text-sm text-ui-ink-muted">No feature enabled.</p>}
        </Section>
      </div>
      <Section id="deploys" icon={Rocket} title="Last deploys">
        <div className="p-5"><EmptyState icon={Rocket} title="No deploys recorded yet" description="Deploys from the panel are recorded once the deploy engine is built (phase 3f)." /></div>
      </Section>
    </div>
  );
}

function RuntimeTab({ data }: { data: ServerStatus }) {
  return (
    <div className="space-y-4">
      <RowsCard data={data} tab="runtime" icon={Wrench} title="Runtime" subtitle="The agent, the clock and maintenance" />
      <Section id="maintenance-windows" icon={Wrench} title="Maintenance windows" subtitle="Alerts are muted inside a window (never a failed backup or the features file)">
        <DataTable label="Maintenance windows" headings={["Started", "Planned end", "Ended", "Reason"]} empty="No maintenance window recorded."
          rows={data.maintenance.map((window) => [
            <RelativeTime value={window.started_at} now={data.now} />,
            <RelativeTime value={window.planned_end} now={data.now} />,
            window.ended_at
              ? <><RelativeTime value={window.ended_at} now={data.now} />{window.ended_by_system ? " (at its planned end)" : ""}</>
              : <ValueBadge badge="muted" />,
            <span className="whitespace-normal">{window.reason}</span>,
          ])} />
      </Section>
    </div>
  );
}
