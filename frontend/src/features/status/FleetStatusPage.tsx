import { AlertOctagon, AlertTriangle, CalendarClock, Server as ServerIcon } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";

import InfoCard from "@/components/crm/InfoCard";
import { PageHeader } from "@/components/crm/PageHeader";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { QueryError } from "@/components/ui/query-error";
import { LabeledSelect, SelectField } from "@/components/ui/select-field";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { useFilterSet } from "@/lib/useFilterSet";
import { cn } from "@/lib/utils";

import { ago, millis, percent, REFRESH_OPTIONS, STATE_LABELS } from "./format";
import { StateBadge } from "./parts";
import { type FleetRow, type HealthState, useGetFleetStatusQuery } from "./statusApi";

const FILTERS = ["state", "client", "provider"] as const;
const STATES: HealthState[] = ["down", "silent", "degraded", "unknown", "maintenance", "ok"];

/** A usage number, red at or above its critical mark and amber at or above its warning mark (the default limits). */
function usage(value: number | null, warning: number, critical: number, text: string) {
  return (
    <span className={cn("tabular-nums", value !== null && value >= critical ? "font-semibold text-red-600" : value !== null && value >= warning ? "font-semibold text-amber-800" : "")}>
      {text}
    </span>
  );
}

function AlertsCell({ row }: { row: FleetRow }) {
  const { critical, warning } = row.alerts;
  if (!critical && !warning) return <span className="text-gray-500">None</span>;
  return (
    <span className="flex flex-wrap gap-1.5">
      {critical > 0 && <span className="rounded-full border border-red-200 bg-red-50 px-2 py-0.5 text-xs font-medium text-red-700">{critical} critical</span>}
      {warning > 0 && <span className="rounded-full border border-amber-200 bg-amber-50 px-2 py-0.5 text-xs font-medium text-amber-800">{warning} warning</span>}
    </span>
  );
}

/**
 * The fleet's status at a glance (design/observability.md §7.1): one row per server, the worst first, with stat
 * cards and filters by state, client and provider. Monthly cost only for holders of servers.costs; nothing here
 * exports, and no business number appears.
 */
export function FleetStatusPage() {
  const me = useMe();
  const seesCosts = hasPermission(me, "servers.costs");
  const { values, apply } = useFilterSet(FILTERS);
  const [refresh, setRefresh] = useState("60000");
  const fleet = useGetFleetStatusQuery(values, { pollingInterval: Number(refresh) });
  const data = fleet.currentData;
  const summary = data?.summary;
  const filtered = FILTERS.some((name) => values[name]);
  const problems = summary ? summary.by_state.down + summary.by_state.silent + summary.by_state.degraded : undefined;

  return (
    <section className="container my-5 min-w-0 space-y-5">
      <PageHeader title="Fleet status" />
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <InfoCard tone="primary" icon={<ServerIcon className="h-5 w-5" />} name="Servers watched" value={summary?.servers}
          detail={summary ? `${summary.by_state.ok} healthy · ${summary.by_state.maintenance} in maintenance` : undefined} />
        <InfoCard tone="red" icon={<AlertOctagon className="h-5 w-5" />} name="Down or silent" value={problems}
          detail={summary ? `${summary.critical_alerts} critical alerts open` : undefined} />
        <InfoCard tone="yellow" icon={<AlertTriangle className="h-5 w-5" />} name="Warnings open" value={summary?.warning_alerts}
          detail="Alerts at warning level, across the fleet" />
        <InfoCard tone="green" icon={<CalendarClock className="h-5 w-5" />} name="Renewing within 14 days" value={summary?.renewing_soon}
          detail="Provider renewal dates" />
      </div>

      <div className="rounded-[8px] border bg-white shadow-md">
        <div className="flex flex-wrap items-end gap-4 border-b border-border p-4">
          <LabeledSelect label="State" colon={false} wrapperClassName="flex w-44 flex-col gap-2" value={values.state}
            onValueChange={(state) => apply({ state })}
            options={[{ value: "", label: "Every state" }, ...STATES.map((state) => ({ value: state, label: STATE_LABELS[state] }))]} />
          <LabeledSelect label="Client" colon={false} wrapperClassName="flex w-56 flex-col gap-2" value={values.client}
            onValueChange={(client) => apply({ client })}
            options={[{ value: "", label: "Every client" }, ...(data?.clients ?? []).map((client) => ({ value: client.id, label: client.name }))]} />
          <LabeledSelect label="Provider" colon={false} wrapperClassName="flex w-44 flex-col gap-2" value={values.provider}
            onValueChange={(provider) => apply({ provider })}
            options={[{ value: "", label: "Every provider" }, ...(data?.providers ?? []).map((provider) => ({ value: provider, label: provider }))]} />
          {filtered && (
            <Button type="button" variant="ghost" onClick={() => apply({ state: "", client: "", provider: "" })}>Clear filters</Button>
          )}
          <div className="ms-auto flex items-center gap-2">
            <span className="text-sm text-gray-500">Auto-refresh</span>
            <SelectField aria-label="Auto-refresh" value={refresh} onValueChange={setRefresh} options={REFRESH_OPTIONS} className="h-10 w-28" />
          </div>
        </div>

        {fleet.isError ? (
          <div className="p-4"><QueryError title="Could not load the fleet status" error={fleet.error} retry={fleet.refetch} /></div>
        ) : !data ? (
          <div role="status" aria-label="Loading the fleet status" className="space-y-2 p-4">
            {Array.from({ length: 5 }, (_, index) => <Skeleton key={index} className="h-12 w-full" />)}
          </div>
        ) : !data.results.length ? (
          <div className="p-6">
            <EmptyState icon={ServerIcon} title={filtered ? "No server matches these filters" : "No server is watched yet"}
              description={filtered ? "Clear a filter to see more servers." : "Servers appear here once they are recorded in the panel."} />
          </div>
        ) : (
          <div className="overflow-x-auto">
            <Table aria-label="Fleet status">
              <TableHeader className="bg-gray-50">
                <TableRow>
                  {["Server", "State", "Alerts", "CPU", "Memory", "Disk", "p95", "Uptime 30 d", "Version", "Last report",
                    ...(seesCosts ? ["Monthly cost"] : [])].map((heading) => <TableHead key={heading} scope="col">{heading}</TableHead>)}
                </TableRow>
              </TableHeader>
              <TableBody>
                {data.results.map((row) => (
                  <TableRow key={row.id}>
                    <TableCell>
                      <Link to={`/fleet/servers/${encodeURIComponent(row.id)}/status`} className="font-medium text-primary hover:underline">{row.label}</Link>
                      <p className="text-xs text-gray-500">{[row.client_name ?? "No client", row.stage, row.provider].filter(Boolean).join(" · ")}</p>
                    </TableCell>
                    <TableCell><StateBadge state={row.state} /></TableCell>
                    <TableCell><AlertsCell row={row} /></TableCell>
                    <TableCell>{usage(row.cpu_pct, 80, 95, percent(row.cpu_pct, 0))}</TableCell>
                    <TableCell>{usage(row.mem_pct, 85, 95, percent(row.mem_pct, 0))}</TableCell>
                    <TableCell>{usage(row.disk_pct, 80, 90, percent(row.disk_pct, 0))}</TableCell>
                    <TableCell>{usage(row.p95_ms, 800, 2000, millis(row.p95_ms))}</TableCell>
                    <TableCell className="tabular-nums">{row.uptime_30d === null ? "—" : `${row.uptime_30d} %`}</TableCell>
                    <TableCell>
                      <span dir="ltr">{row.version ?? "—"}</span>
                      {row.features_days_left !== null && (
                        <p className={cn("text-xs", row.features_days_left <= 30 ? "text-amber-800" : "text-gray-500")}>features: {row.features_days_left} days left</p>
                      )}
                    </TableCell>
                    <TableCell className={cn("text-sm", row.report_fresh ? "text-gray-600" : "text-gray-500")}>
                      {row.last_report_at ? ago(row.last_report_at, data.now) : "never"}
                      {!row.report_fresh && row.last_report_at && <span className="block text-xs">stale</span>}
                    </TableCell>
                    {seesCosts && (
                      <TableCell className="tabular-nums">{row.monthly_cost ? `${row.monthly_cost.amount} ${row.monthly_cost.currency}` : "—"}</TableCell>
                    )}
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
        )}
      </div>
    </section>
  );
}
