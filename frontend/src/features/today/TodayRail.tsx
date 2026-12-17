import { Link } from "react-router";

import { Dot } from "@/components/ds/Dot";
import { Num } from "@/components/ds/Num";
import { SegmentedProgress } from "@/components/ds/SegmentedProgress";
import { RightRail } from "@/components/layout/RightRail";
import { useT } from "@/i18n";

import { type Item, openedMs } from "./model";
import type { Today } from "./todayApi";
import { duration } from "./text";

/**
 * The page's right rail (320 px, from 1280 px up): the open alerts as grouped, and the onboardings in progress with their
 * steps. The fleet squares of the design are not here: the Today read carries no fleet data, and the page makes no second
 * request for it.
 */
export function TodayRail({ sections, items, now }: { sections: Today["sections"]; items: Item[]; now: Date }) {
  const { t, tc } = useT();
  const alerts = items.filter((item) => item.kind === "alert");
  const onboardings = sections.onboardings?.results ?? [];
  if (!sections.alerts && !sections.onboardings) return null;
  return (
    <RightRail>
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
                  <span className="[unicode-bidi:isolate]">{item.rows[0]!.text}</span>{item.rows.length > 1 ? <> <Num className="font-normal text-t3">×{item.rows.length}</Num></> : null}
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
                {/* <bdi> isolates a Latin name inside Arabic text; font-sans because the global bdi rule is the mono face of numbers */}
                <bdi className="min-w-0 truncate font-sans font-medium text-t1">{row.client.name}</bdi>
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
