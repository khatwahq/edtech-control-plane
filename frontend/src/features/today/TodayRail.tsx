import { Link } from "react-router";

import { Dot } from "@/components/ds/Dot";
import { Iso, Msg } from "@/components/ds/Iso";
import { Num } from "@/components/ds/Num";
import { SegmentedProgress } from "@/components/ds/SegmentedProgress";
import { RightRail } from "@/components/layout/RightRail";
import type { FleetStatus, HealthState } from "@/features/status/statusApi";
import { useT } from "@/i18n";
import { alertText } from "@/i18n/alertText";
import { cn } from "@/lib/utils";

import { DOT, type FleetFigures, stripOf } from "./fleet";
import { type Item, openedMs } from "./model";
import type { Today } from "./todayApi";
import { duration } from "./text";

const STATE_LABEL = {
  ok: "today.fleet.up", unknown: "today.fleet.unmonitored", down: "today.fleet.down",
  silent: "today.fleet.silent", degraded: "today.fleet.degraded", maintenance: "today.fleet.maintenance",
} as const satisfies Record<HealthState, string>;

const SQUARE = { success: "bg-success", warning: "bg-warning", danger: "bg-danger", grey: "bg-line-panel" } as const;

/**
 * The page's right rail (320 px, from 1280 px up): the fleet (one square per server, only for a person who reads servers),
 * the open alerts as grouped, and the onboardings in progress with their steps. The fleet comes from the Servers status
 * page's own read (`fleet`), not from the Today read; while it loads or when it fails the card is not drawn.
 */
export function TodayRail({ sections, items, now, fleet, figures }: {
  sections: Today["sections"]; items: Item[]; now: Date; fleet?: FleetStatus; figures?: FleetFigures;
}) {
  const { t, tc, language } = useT();
  const alerts = items.filter((item) => item.kind === "alert");
  const onboardings = sections.onboardings?.results ?? [];
  const showFleet = fleet !== undefined && figures !== undefined && figures.total > 0;
  if (!sections.alerts && !sections.onboardings && !showFleet) return null;
  return (
    <RightRail>
      {showFleet ? (
        <section aria-labelledby="rail-fleet" className="flex flex-col gap-3">
          <div className="flex items-baseline justify-between">
            <h2 id="rail-fleet" className="m-0 text-section font-semibold text-t1"><Link to="/servers" className="hover:underline">{t("today.rail.fleet")}</Link></h2>
            <span className={cn("text-meta", figures.tone === "success" ? "text-positive" : figures.tone === "warning" ? "text-t2" : "text-danger")}>
              <Msg text={tc("today.rail.fleetUp", figures.total)} values={{ ratio: <Num>{figures.up} / {figures.total}</Num> }} />
            </span>
          </div>
          <ul className="m-0 flex list-none flex-wrap gap-[5px] p-0">
            {stripOf(fleet).map((row) => (
              <li key={row.id}>
                <Link to={`/fleet/servers/${encodeURIComponent(row.id)}/status`} title={row.label}
                  aria-label={t("today.rail.dotLabel", { name: row.label, state: t(STATE_LABEL[row.state]) })}
                  className={cn("block size-[18px] rounded-[5px] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring", SQUARE[DOT[row.state]])} />
              </li>
            ))}
          </ul>
          {figures.unmonitored > 0 ? <p className="m-0 text-meta leading-normal text-t3">{tc("today.rail.unmonitored", figures.unmonitored)}</p> : null}
        </section>
      ) : null}
      {sections.alerts ? (
        <section aria-labelledby="rail-alerts" className="flex flex-col gap-3">
          <div className="flex items-baseline justify-between">
            <h2 id="rail-alerts" className="m-0 text-section font-semibold text-t1">{t("today.rail.alerts")}</h2>
            <Link to="/alerts" className="text-meta text-t3 hover:text-t1">{t("today.rail.all")}</Link>
          </div>
          {alerts.map((item) => item.kind === "alert" && (
            <div key={item.key} className="flex gap-2.5">
              <Dot status={item.status} className="mt-1.5" />
              <div className="min-w-0">
                <div className="text-section font-medium text-t1">
                  <Iso>{alertText(item.rows[0]!.text, language)}</Iso>{item.rows.length > 1 ? <> <Num className="font-normal text-t3">×{item.rows.length}</Num></> : null}
                </div>
                <div className="mt-0.5 text-xs text-t3">{t("today.meta.opened", { dur: duration(tc, now.getTime() - openedMs(item.rows)) })}</div>
              </div>
            </div>
          ))}
        </section>
      ) : null}
      {sections.onboardings ? (
        <section aria-labelledby="rail-onboarding" className="flex flex-col gap-3">
          <h2 id="rail-onboarding" className="m-0 text-section font-semibold text-t1">{t("today.rail.onboarding")}</h2>
          {onboardings.map((row) => (
            <Link key={row.id} to={`/onboarding/${encodeURIComponent(row.id)}`} className="block rounded-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
              <div className="flex justify-between gap-2 text-section">
                <span className="min-w-0 truncate font-medium text-t1"><Iso>{row.client.name}</Iso></span>
                <Num className="text-xs text-t3">{row.steps_done}/{row.steps_total}</Num>
              </div>
              <SegmentedProgress className="mt-2" value={row.steps_done} total={row.steps_total} label={t("sheet.progressLabel", { done: row.steps_done, total: row.steps_total })} />
            </Link>
          ))}
        </section>
      ) : null}
    </RightRail>
  );
}
