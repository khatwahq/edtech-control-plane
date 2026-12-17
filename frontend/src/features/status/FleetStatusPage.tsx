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
import { SeverityBadge } from "@/components/ui/severity-badge";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { RelativeTime } from "@/components/ui/when";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { useFilterSet } from "@/lib/useFilterSet";
import { edgeAttributes, useScrollEdges } from "@/lib/useScrollEdges";
import { cn } from "@/lib/utils";

import { millis, money, OUT_OF_TOUCH, percent, PERIOD_LABELS, REFRESH_OPTIONS, STATE_LABELS, totalsByCurrency, worstSeverity } from "./format";
import { MaybeStale, StateBadge } from "./parts";
import { type FleetRow, type HealthState, useGetFleetStatusQuery } from "./statusApi";

const FILTERS = ["state", "client", "provider"] as const;
const STATES: HealthState[] = ["down", "silent", "degraded", "unknown", "maintenance", "ok"];

/**
 * A usage number, red at or above its critical mark and amber at or above its warning mark (the default limits). When
 * the row's values are not current it is dimmed, without a level colour, and says when it was measured.
 */
function usage(row: FleetRow, stale: boolean, now: string, value: number | null, warning: number, critical: number, text: string) {
  const level = value !== null && value >= critical ? "font-semibold text-ui-bad" : value !== null && value >= warning ? "font-semibold text-ui-warn" : "";
  // The "as of 20 min ago" line under a stale value stays on one line (MaybeStale): the table scrolls sideways inside
  // its card when the columns are wider than the page, so a stale row is two lines tall, not three.
  return (
    <MaybeStale stale={stale && value !== null} at={row.last_report_at} now={now} className={cn("tabular-nums", level)}>
      {text}
    </MaybeStale>
  );
}

/** The worst open alert, as a severity badge, with the counts under it. */
function WorstAlertCell({ row }: { row: FleetRow }) {
  const { critical, warning } = row.alerts;
  const worst = worstSeverity(row.alerts);
  if (!worst) return <span className="text-ui-ink-muted">None</span>;
  return (
    <div className="space-y-1">
      <SeverityBadge severity={worst} />
      <p className="text-xs text-ui-ink-soft">{[critical && `${critical} critical`, warning && `${warning} warning`].filter(Boolean).join(" · ")}</p>
    </div>
  );
}

function CostCell({ cost }: { cost: FleetRow["monthly_cost"] }) {
  if (!cost) return <span className="text-ui-ink-muted">—</span>;
  return (
    <>
      <span className="tabular-nums whitespace-nowrap">{money(cost.amount, cost.currency)}</span>
      {cost.period !== "month" && (
        <p className="max-w-[6rem] text-xs text-ui-ink-muted">billed {PERIOD_LABELS[cost.period] ?? cost.period}: {money(cost.billed, cost.currency)}</p>
      )}
    </>
  );
}

/**
 * The fleet's status at a glance (design/observability.md §7.1): one row per server, the worst first, with stat
 * cards and filters by state, client and provider. The worst open alert and the reachability state (§4) are two
 * columns, so a server that answers but has a critical alert never reads as fine. Values of a server that is down or
 * silent are dimmed with their age. Monthly cost only for holders of servers.costs, one subtotal per currency (no
 * conversion); nothing here exports, and no business number appears. The table is never cut: it is condensed (tight
 * cells, detail lines that wrap), and where the card is still narrower it scrolls sideways inside the card, with an
 * always-drawn scrollbar and a fade on the side that hides columns; the filters and the cost line stay put.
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
  const [scroller, edges] = useScrollEdges<HTMLDivElement>();
  const problems = summary ? summary.by_state.down + summary.by_state.silent + summary.by_state.degraded : undefined;

  return (
    <section className="container my-5 min-w-0 space-y-5">
      <PageHeader title="Fleet status" />
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <InfoCard tone="primary" icon={<ServerIcon className="h-5 w-5" />} name="Servers watched" value={summary?.servers}
          detail={summary ? `${summary.by_state.ok} up · ${summary.by_state.maintenance} in maintenance` : undefined} />
        <InfoCard tone="red" icon={<AlertOctagon className="h-5 w-5" />} name="Down or silent" value={problems}
          detail={summary ? `${summary.critical_alerts} critical alerts open` : undefined} />
        <InfoCard tone="yellow" icon={<AlertTriangle className="h-5 w-5" />} name="Warnings open" value={summary?.warning_alerts}
          detail="Alerts at warning level, across the fleet" />
        <InfoCard tone="green" icon={<CalendarClock className="h-5 w-5" />} name="Renewing within 14 days" value={summary?.renewing_soon}
          detail="Provider renewal dates" />
      </div>

      <div className="rounded-2xl border border-ui-line bg-ui-card shadow-sm">
        <div className="flex flex-wrap items-end gap-4 border-b border-ui-line p-4">
          <LabeledSelect label="Reachability" colon={false} wrapperClassName="flex w-44 flex-col gap-2" value={values.state}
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
            <span className="text-sm text-ui-ink-muted">Auto-refresh</span>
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
          <>
            <div className="scroll-x-frame" {...edgeAttributes(edges)}>
              <div ref={scroller} role="region" aria-label="Fleet status table, scrolls sideways" tabIndex={0}
                className="scroll-x-visible overflow-x-auto rounded-b-2xl focus-visible:outline-2 focus-visible:outline-primary">
                <Table aria-label="Fleet status" overflow={false}>
                  <TableHeader className="bg-ui-sunken">
                    <TableRow>
                      {["Server", "Worst alert", "Reachability", "CPU", "Memory", "Disk", "p95", "Uptime 30 d", "Version", "Reported",
                        ...(seesCosts ? ["Monthly cost"] : [])].map((heading) => <TableHead key={heading} scope="col" className="px-3">{heading}</TableHead>)}
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {data.results.map((row) => {
                      const stale = OUT_OF_TOUCH.includes(row.state) || (!row.report_fresh && row.last_report_at !== null);
                      return (
                        <TableRow key={row.id} data-stale={stale || undefined}>
                          <TableCell className="px-3">
                            <Link to={`/fleet/servers/${encodeURIComponent(row.id)}/status`} className="font-medium text-primary hover:underline">{row.label}</Link>
                            <p className="max-w-[11rem] text-xs text-ui-ink-muted">{[row.client_name ?? "No client", row.stage, row.provider].filter(Boolean).join(" · ")}</p>
                          </TableCell>
                          <TableCell className="px-3"><WorstAlertCell row={row} /></TableCell>
                          <TableCell className="px-3"><StateBadge state={row.state} /></TableCell>
                          <TableCell className="px-3">{usage(row, stale, data.now, row.cpu_pct, 80, 95, percent(row.cpu_pct, 0))}</TableCell>
                          <TableCell className="px-3">{usage(row, stale, data.now, row.mem_pct, 85, 95, percent(row.mem_pct, 0))}</TableCell>
                          <TableCell className="px-3">{usage(row, stale, data.now, row.disk_pct, 80, 90, percent(row.disk_pct, 0))}</TableCell>
                          <TableCell className="px-3">{usage(row, stale, data.now, row.p95_ms, 800, 2000, millis(row.p95_ms))}</TableCell>
                          <TableCell className="px-3 tabular-nums">{row.uptime_30d === null ? "—" : `${row.uptime_30d} %`}</TableCell>
                          <TableCell className="px-3">
                            <span dir="ltr">{row.version ?? "—"}</span>
                            {row.features_days_left !== null && (
                              <p className={cn("whitespace-nowrap text-xs", row.features_days_left <= 30 ? "text-ui-warn" : "text-ui-ink-muted")}>features: {row.features_days_left} days left</p>
                            )}
                          </TableCell>
                          <TableCell className={cn("px-3 text-sm", row.report_fresh ? "text-ui-ink-soft" : "text-ui-ink-muted")}>
                            <RelativeTime value={row.last_report_at} now={data.now} />
                            {!row.report_fresh && row.last_report_at && <span className="block text-xs">stale</span>}
                          </TableCell>
                          {seesCosts && <TableCell className="px-3"><CostCell cost={row.monthly_cost} /></TableCell>}
                        </TableRow>
                      );
                    })}
                  </TableBody>
                </Table>
              </div>
            </div>
            {seesCosts && <CostTotals rows={data.results} />}
          </>
        )}
      </div>
    </section>
  );
}

/**
 * The monthly cost of the rows shown, one subtotal per currency ("USD 120.00 · EUR 45.00"). Never one converted total:
 * that would need an exchange rate from outside the panel (decision 18).
 */
function CostTotals({ rows }: { rows: FleetRow[] }) {
  const totals = totalsByCurrency(rows.flatMap((row) => (row.monthly_cost ? [row.monthly_cost] : [])));
  if (!totals.length) return null;
  return (
    <p aria-label="Monthly cost by currency" className="flex flex-wrap items-baseline justify-end gap-x-2 border-t border-ui-line px-4 py-3 text-sm text-ui-ink-soft">
      <span>Monthly cost of these servers, by currency (not converted):</span>
      <span className="font-semibold text-ui-ink tabular-nums">{totals.map((total) => money(total.amount, total.currency)).join(" · ")}</span>
    </p>
  );
}
