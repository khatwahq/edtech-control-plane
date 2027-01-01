import { useState, type ReactNode } from "react";
import { Link } from "react-router";

import { Button } from "@/components/ui/button";
import { QueryError } from "@/components/ui/query-error";
import { SelectField } from "@/components/ui/select-field";
import { Skeleton } from "@/components/ui/skeleton";
import { RelativeTime } from "@/components/ui/when";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { useFilterSet } from "@/lib/useFilterSet";
import { useT } from "@/i18n";
import { statusText } from "@/i18n/statusRows";
import { edgeAttributes, useScrollEdges } from "@/lib/useScrollEdges";
import { cn } from "@/lib/utils";
import { useBoardText, useFilledBoardText } from "@/pages/designV2/useBoardText";

import { millis, OUT_OF_TOUCH, percent, PERIOD_LABELS, REFRESH_OPTIONS, STAGE_TEXT, STATE_LABELS, totalsByCurrency, worstSeverity } from "./format";
import { MaybeStale, PHONE_CARDS, StateBadge, WorstBadge } from "./parts";
import { useCostText } from "./costText";
import { type FleetRow, type HealthState, useGetFleetStatusQuery } from "./statusApi";

const FILTERS = ["state", "client", "provider"] as const;
const STATES: HealthState[] = ["down", "silent", "degraded", "unknown", "maintenance", "ok"];
const COLUMNS = ["Server", "Worst alert", "Reachability", "CPU", "Memory", "Disk", "p95", "Uptime 30 d", "Version", "Reported"];
const HEAD = "first:ps-4 last:pe-4 px-2 py-2.5 text-start align-bottom leading-[1.4] text-[12.5px] font-medium text-t3";
const CELL = "px-2 py-3 text-start align-middle first:ps-4 last:pe-4";

/** A figure or an amount: it reads left to right and still stands at the column's start. */
const Figure = ({ children, className }: { children: ReactNode; className?: string }) => <span dir="ltr" className={cn("whitespace-nowrap tabular-nums", className)}>{children}</span>;

/**
 * A usage number, red at or above its critical mark and amber at or above its warning mark (the default limits). When
 * the row's values are not current it is dimmed, without a level colour, and says when it was measured (MaybeStale).
 * That line may wrap, so all the columns fit a 1440 px screen; on a narrower one the table scrolls inside its card, and
 * on a phone each row is a card.
 */
function usage(row: FleetRow, stale: boolean, now: string, value: number | null, warning: number, critical: number, text: string) {
  const level = value !== null && value >= critical ? "font-semibold text-bad" : value !== null && value >= warning ? "font-semibold text-warn-text" : "";
  return (
    <MaybeStale stale={stale && value !== null} at={row.last_report_at} now={now} className={level}>
      <Figure>{text}</Figure>
    </MaybeStale>
  );
}

/** The worst open alert, as a severity badge, with the counts under it. */
function WorstAlertCell({ row }: { row: FleetRow }) {
  const tx = useBoardText();
  const fill = useFilledBoardText();
  const { critical, warning } = row.alerts;
  const worst = worstSeverity(row.alerts);
  if (!worst) return <span className="text-t3">{tx("None · state")}</span>;
  return (
    <div className="flex flex-col items-start gap-1">
      <WorstBadge severity={worst} />
      <span className="text-[12px] text-t3">{[critical && fill("{count} critical", { count: critical }), warning && fill("{count} warning", { count: warning })].filter(Boolean).join(" · ")}</span>
    </div>
  );
}

function CostCell({ cost }: { cost: FleetRow["monthly_cost"] }) {
  const tx = useBoardText();
  const costText = useCostText();
  if (!cost) return <span className="text-t3">—</span>;
  return (
    <>
      <Figure>{costText(cost.amount, cost.currency)}</Figure>
      {cost.period !== "month" && (
        <p className="m-0 max-w-[6rem] text-[12px] text-t3">{tx(`billed ${PERIOD_LABELS[cost.period] ?? cost.period}:`)} <bdi dir="ltr" className="font-sans">{costText(cost.billed, cost.currency)}</bdi></p>
      )}
    </>
  );
}

/** One figure of the strip above the table. A figure still loading is a grey bar, never a zero. */
function Stat({ label, value, detail, alert }: { label: string; value: number | undefined; detail?: string; alert?: boolean }) {
  return (
    <div className="flex min-w-0 flex-col gap-1 rounded-xl border border-line px-[18px] py-4">
      <span className="text-meta font-medium text-t3">{label}</span>
      {value === undefined ? <Skeleton aria-hidden className="h-8 w-12" />
        : <span className={cn("text-[26px] font-semibold leading-[1.2] tabular-nums text-t1", alert && value > 0 && "text-bad")}>{value}</span>}
      <span className="min-h-[18px] text-[12px] text-t3 ar:text-[12.5px]">{detail}</span>
    </div>
  );
}

/**
 * The fleet's status at a glance (design/observability.md §7.1): one row per server, the worst first, with four
 * figures and filters by state, client and provider. The worst open alert and the reachability state (§4) are two
 * columns, so a server that answers but has a critical alert never reads as fine. Values of a server that is down or
 * silent are dimmed with their age. Monthly cost only for holders of servers.costs, one subtotal per currency (no
 * conversion); nothing here exports, and no business number appears. The table is never cut: on a phone each server is a
 * card with every value under its name (PHONE_CARDS); on a wider screen where the card is narrower than the table it
 * scrolls sideways inside the card, with an always-drawn scrollbar and a fade on the side that hides columns; the
 * filters and the cost line stay put.
 */
export function FleetStatusPage() {
  const { language } = useT();
  const tx = useBoardText();
  const fill = useFilledBoardText();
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
    <section className="container flex min-w-0 flex-col gap-6">
      <div className="flex min-w-0 flex-col gap-1">
        <h1 className="m-0 text-[28px] font-semibold leading-[1.3] text-t1 en:tracking-[-0.03em] ar:text-[26px]">{tx("Fleet status")}</h1>
        <p className="m-0 text-[13.5px] text-t3">{tx("Every server's last report and outside check, the worst first")}</p>
      </div>
      <div className="grid grid-cols-2 gap-3 xl:grid-cols-4">
        <Stat label={tx("Servers watched")} value={summary?.servers}
          detail={summary && fill("{up} up · {maintenance} in maintenance", { up: summary.by_state.ok, maintenance: summary.by_state.maintenance })} />
        <Stat alert label={tx("Down, silent or degraded")} value={problems} detail={summary && fill("{count} critical alerts open", { count: summary.critical_alerts })} />
        <Stat label={tx("Warnings open")} value={summary?.warning_alerts} detail={tx("Alerts at warning level, on all servers")} />
        <Stat label={tx("Renewing within 14 days")} value={summary?.renewing_soon} detail={tx("Provider renewal dates")} />
      </div>

      <div className="flex min-w-0 flex-col gap-3">
        <div className="flex flex-wrap items-center gap-2">
          <SelectField aria-label={tx("Reachability")} className="w-40 max-sm:min-w-[45%] max-sm:flex-1" value={values.state} onValueChange={(state) => apply({ state })}
            options={[{ value: "", label: tx("Every state") }, ...STATES.map((state) => ({ value: state, label: tx(STATE_LABELS[state]) }))]} />
          <SelectField aria-label={tx("Client")} className="w-48 max-sm:min-w-[45%] max-sm:flex-1" value={values.client} onValueChange={(client) => apply({ client })}
            options={[{ value: "", label: tx("Every client") }, ...(data?.clients ?? []).map((client) => ({ value: client.id, label: client.name }))]} />
          <SelectField aria-label={tx("Provider")} className="w-40 max-sm:min-w-[45%] max-sm:flex-1" value={values.provider} onValueChange={(provider) => apply({ provider })}
            options={[{ value: "", label: tx("Every provider") }, ...(data?.providers ?? []).map((provider) => ({ value: provider, label: provider }))]} />
          {filtered && <Button type="button" variant="ghost" onClick={() => apply({ state: "", client: "", provider: "" })}>{tx("Clear filters")}</Button>}
          <span className="ms-auto flex items-center gap-2">
            <span className="text-[13px] text-t3">{tx("Auto-refresh")}</span>
            <SelectField aria-label={tx("Auto-refresh")} value={refresh} onValueChange={setRefresh} options={REFRESH_OPTIONS.map((option) => ({ ...option, label: tx(option.label) }))} className="w-28" />
          </span>
        </div>

        {fleet.isError ? (
          <QueryError title={tx("Could not load the fleet status")} error={fleet.error} retry={fleet.refetch} />
        ) : !data ? (
          <div role="status" aria-label={tx("Loading the fleet status")} className="flex flex-col gap-2">
            {Array.from({ length: 5 }, (_, index) => <Skeleton key={index} className="h-12 w-full" />)}
          </div>
        ) : !data.results.length ? (
          <div className="rounded-xl border border-dashed border-line px-4 py-10 text-center">
            <div className="text-[14px] font-semibold text-t1 ar:text-[15px]">{tx(filtered ? "No server matches these filters" : "No server is watched yet")}</div>
            <div className="mt-1 text-[13px] text-t3 ar:text-[13.5px]">{tx(filtered ? "Clear a filter to see more servers." : "Servers appear here once they are recorded in the panel.")}</div>
          </div>
        ) : (
          <div className="overflow-hidden rounded-xl border border-line">
            <div className="scroll-x-frame" {...edgeAttributes(edges)}>
              <div ref={scroller} role="region" aria-label={tx("Fleet status table, scrolls sideways")} tabIndex={0}
                className="scroll-x-visible overflow-x-auto focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-primary">
                <table role="table" aria-label={tx("Fleet status")} className={cn("w-full! border-collapse text-[13px] text-t1 min-[760px]:min-w-[1060px]!", PHONE_CARDS)}>
                  <thead role="rowgroup" className="border-b border-line bg-soft">
                    <tr role="row">{[...COLUMNS, ...(seesCosts ? ["Monthly cost"] : [])].map((heading) => <th key={heading} role="columnheader" scope="col" className={HEAD}>{tx(heading)}</th>)}</tr>
                  </thead>
                  <tbody role="rowgroup" className="divide-y divide-line">
                    {data.results.map((row) => {
                      const stale = OUT_OF_TOUCH.includes(row.state) || (!row.report_fresh && row.last_report_at !== null);
                      const days = row.features_days_left;
                      return (
                        <tr role="row" key={row.id} data-stale={stale || undefined}>
                          <td role="cell" data-label={tx("Server")} className={CELL}>
                            <Link to={`/fleet/servers/${encodeURIComponent(row.id)}/status`} className="font-medium text-primary-text hover:underline"><bdi dir="ltr" className="font-sans">{row.label}</bdi></Link>
                            <p className="m-0 min-w-[9rem] whitespace-normal text-[12px] text-t3">
                              {row.client_name ? <span dir="auto">{row.client_name}</span> : tx("No client")}
                              {row.stage && <>{" "}<span className="whitespace-nowrap">· {tx(STAGE_TEXT[row.stage] ?? row.stage)}</span></>}
                              {row.provider && <>{" "}<span className="whitespace-nowrap">· <span dir="auto">{row.provider}</span></span></>}
                            </p>
                          </td>
                          <td role="cell" data-label={tx("Worst alert")} className={CELL}><WorstAlertCell row={row} /></td>
                          <td role="cell" data-label={tx("Reachability")} className={CELL}><StateBadge state={row.state} /></td>
                          <td role="cell" data-label={tx("CPU")} className={CELL}>{usage(row, stale, data.now, row.cpu_pct, 80, 95, percent(row.cpu_pct, 0))}</td>
                          <td role="cell" data-label={tx("Memory")} className={CELL}>{usage(row, stale, data.now, row.mem_pct, 85, 95, percent(row.mem_pct, 0))}</td>
                          <td role="cell" data-label={tx("Disk")} className={CELL}>{usage(row, stale, data.now, row.disk_pct, 80, 90, percent(row.disk_pct, 0))}</td>
                          <td role="cell" data-label={tx("p95")} className={CELL}>{usage(row, stale, data.now, row.p95_ms, 800, 2000, millis(row.p95_ms))}</td>
                          <td role="cell" data-label={tx("Uptime 30 d")} className={CELL}><Figure>{row.uptime_30d === null ? "—" : `${row.uptime_30d} %`}</Figure></td>
                          <td role="cell" data-label={tx("Version")} className={CELL}>
                            <Figure>{row.version ?? "—"}</Figure>
                            {days !== null && (
                              <p className={cn("m-0 text-[12px]", days <= 30 ? "text-warn-text" : "text-t3")}>
                                {days < 0 ? tx("features: expired") : `${tx("features:")} ${statusText(`${days} days left`, language)}`}
                              </p>
                            )}
                          </td>
                          <td role="cell" data-label={tx("Reported")} className={cn(CELL, "whitespace-nowrap text-t2")}>
                            <RelativeTime value={row.last_report_at} now={data.now} />
                            {!row.report_fresh && row.last_report_at && <span className="block text-[12px] text-t3">{tx("stale")}</span>}
                          </td>
                          {seesCosts && <td role="cell" data-label={tx("Monthly cost")} className={CELL}><CostCell cost={row.monthly_cost} /></td>}
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            </div>
            {seesCosts && <CostTotals rows={data.results} />}
          </div>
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
  const tx = useBoardText();
  const costText = useCostText();
  const totals = totalsByCurrency(rows.flatMap((row) => (row.monthly_cost ? [row.monthly_cost] : [])));
  if (!totals.length) return null;
  return (
    <p aria-label={tx("Monthly cost by currency")} className="m-0 flex flex-wrap items-baseline gap-x-2 border-t border-line px-3 py-3 text-[13px] text-t3">
      <span>{tx("Monthly cost of these servers, by currency (not converted):")}</span>
      <span className="font-semibold tabular-nums text-t1">{totals.map((total) => costText(total.amount, total.currency)).join(" · ")}</span>
    </p>
  );
}
