import type { ReactNode } from "react";

import { SegmentedControl } from "@/components/ui/segmented-control";
import { StatusBadge, type BadgeTone } from "@/components/ui/status-badge";
import { RelativeTime } from "@/components/ui/when";
import { useT } from "@/i18n";
import { statusName, statusText } from "@/i18n/statusRows";
import { edgeAttributes, useScrollEdges } from "@/lib/useScrollEdges";
import { cn } from "@/lib/utils";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { isStale, LIMITS_TEXT, RANGE_LABELS, SOURCES, STATE_LABELS } from "./format";
import type { Badge, ChartRange, HealthState, ValueRow } from "./statusApi";

const BADGE_TONES: Record<Badge, BadgeTone> = { healthy: "ok", warning: "warn", critical: "bad", stale: "neutral", muted: "blue" };

/** A value's level as a badge. `children` names it in the row's own words ("running"); without them it is the level. */
export function ValueBadge({ badge, children }: { badge: Badge; children?: ReactNode }) {
  const tx = useBoardText();
  return <StatusBadge dot tone={BADGE_TONES[badge]}>{children ?? tx(`${badge} · state`)}</StatusBadge>;
}

const STATE_TONES: Record<HealthState, BadgeTone> = {
  ok: "ok", degraded: "warn", down: "bad", silent: "warn", maintenance: "blue", unknown: "neutral",
};

export function StateBadge({ state, className }: { state: HealthState; className?: string }) {
  const tx = useBoardText();
  return <StatusBadge dot tone={STATE_TONES[state] ?? "neutral"} className={className}>{tx(STATE_LABELS[state] ?? state)}</StatusBadge>;
}

/** The worst open alert as a badge: "Critical" or "Warning". */
export function WorstBadge({ severity }: { severity: "critical" | "warning" }) {
  const tx = useBoardText();
  return (
    <span data-severity={severity} className="inline-flex">
      <StatusBadge dot tone={severity === "critical" ? "bad" : "warn"}>{tx(severity === "critical" ? "Critical" : "Warning")}</StatusBadge>
    </span>
  );
}

/**
 * On a phone a wide table's rows become cards (put on the `table`): the first value across the card, the others two in a
 * line, each under its column's name, which its cell carries in `data-label`. The heads are then only read out. The
 * elements also carry their table roles, which a browser drops with the table's own layout. From 760px nothing changes.
 */
export const PHONE_CARDS =
  "max-[760px]:block max-[760px]:w-full! max-[760px]:min-w-0! " +
  "max-[760px]:[&_thead]:sr-only max-[760px]:[&_tbody]:block " +
  "max-[760px]:[&_tbody_tr]:grid max-[760px]:[&_tbody_tr]:grid-cols-2 max-[760px]:[&_tbody_tr]:gap-x-4 max-[760px]:[&_tbody_tr]:gap-y-3 max-[760px]:[&_tbody_tr]:p-4 " +
  "max-[760px]:[&_td]:block max-[760px]:[&_td]:min-w-0 max-[760px]:[&_td]:p-0! max-[760px]:[&_td]:wrap-anywhere " +
  "max-[760px]:[&_td:first-child]:col-span-2 max-[760px]:[&_td:last-child:nth-child(even)]:col-span-2 " +
  "max-[760px]:[&_td[data-label]]:before:mb-0.5 max-[760px]:[&_td[data-label]]:before:block max-[760px]:[&_td[data-label]]:before:text-[12px] max-[760px]:[&_td[data-label]]:before:font-normal max-[760px]:[&_td[data-label]]:before:text-t3 max-[760px]:[&_td[data-label]]:before:content-[attr(data-label)]";

/** "Source: server agent · last check 2 min ago · data fresh · limits: warning 80, critical 95", the time on hover. */
export function SourceLine({ row, now }: { row: ValueRow; now: string }) {
  const { language } = useT();
  const tx = useBoardText();
  const limits = row.limits ? LIMITS_TEXT(row.limits, language) : "";
  return (
    <p className="m-0 mt-0.5 text-[12px] leading-[1.6] text-t3">
      {tx("Source:")} {tx(SOURCES[row.source])}
      {row.source !== "panel" && <> · {tx("last check")} <RelativeTime value={row.checked_at} now={now} /> · {tx(row.fresh ? "data fresh" : "data stale")}</>}
      {limits && ` · ${limits}`}
    </p>
  );
}

/**
 * A value that may be old (owner, 2026-12-07): when the server is down or its agent silent, or the value's source is
 * stale, it is dimmed and says when it was measured ("as of 12 min ago"), so it never reads as current.
 */
export function MaybeStale({ stale, at, now, children, className, align = "start" }: {
  stale: boolean;
  align?: "start" | "end";
  at: string | null;
  now: string;
  children: ReactNode;
  className?: string;
}) {
  const tx = useBoardText();
  if (!stale) return <span className={className}>{children}</span>;
  return (
    <span data-stale="true" className={cn("inline-flex flex-col", align === "end" ? "items-end text-end" : "items-start")}>
      <span className={cn(className, "font-normal text-t3")}>{children}</span>
      <span className="text-[11.5px] font-normal text-t3">{tx("as of · state")} <RelativeTime value={at} now={now} empty={tx("an unknown time")} className="whitespace-nowrap" /></span>
    </span>
  );
}

/**
 * The rows of a section: name, detail line and source line at the start, value and badge at the end (under them on a
 * phone). A value the agent or the probe measured is shown stale when its source is (`fresh` false), and an agent value
 * is also stale while the server is down or its agent silent.
 */
export function ValueRows({ rows, now, label, state }: { rows: ValueRow[]; now: string; label: string; state: HealthState }) {
  const { language } = useT();
  return (
    <ul aria-label={label} className="m-0 list-none divide-y divide-line p-0">
      {rows.map((row) => {
        const name = statusName(row.name, language);
        return (
          <li key={row.key} aria-label={name} className="flex items-start justify-between gap-x-6 gap-y-2 px-5 py-3.5 max-sm:flex-col">
            <div className="min-w-0 max-w-full [overflow-wrap:anywhere]">
              <p className="m-0 text-[13.5px] font-medium text-t1">{name}</p>
              {row.detail && <p className="m-0 mt-0.5 break-words text-[13px] text-t2">{statusText(row.detail, language)}</p>}
              <SourceLine row={row} now={now} />
            </div>
            <div className="flex shrink-0 items-center gap-3">
              <MaybeStale stale={isStale(row, state)} at={row.checked_at} now={now} align="end" className="text-[13.5px] font-semibold tabular-nums text-t1">
                <span dir="auto">{statusText(row.value, language)}</span>
              </MaybeStale>
              <ValueBadge badge={row.badge} />
            </div>
          </li>
        );
      })}
    </ul>
  );
}

/** A card of the page: a title and a sub-line, an optional badge or action, and its content. */
export function Section({ title, subtitle, badge, action, children, id, className }: {
  title: string;
  subtitle?: ReactNode;
  badge?: Badge;
  action?: ReactNode;
  children: ReactNode;
  id: string;
  className?: string;
}) {
  return (
    <section aria-labelledby={id} className={cn("min-w-0 overflow-hidden rounded-xl border border-line", className)}>
      <header className="flex flex-wrap items-center justify-between gap-3 border-b border-line px-5 py-4">
        <div className="min-w-0 flex-1">
          <h2 id={id} className="m-0 text-[15px] font-semibold leading-[1.4] text-t1">{title}</h2>
          {subtitle && <p className="m-0 mt-0.5 text-[12.5px] leading-[1.6] text-t3">{subtitle}</p>}
        </div>
        {action}
        {badge && <ValueBadge badge={badge} />}
      </header>
      {children}
    </section>
  );
}

/** The words of a section with nothing in it. */
export const Nothing = ({ children }: { children: ReactNode }) => <p className="m-0 px-5 py-8 text-center text-[13px] text-t3">{children}</p>;

/** One figure of a strip: its name, the figure and a line under it. */
export function Tile({ label, children, detail }: { label: string; children: ReactNode; detail?: string }) {
  return (
    <div className="flex min-w-0 flex-col items-start gap-1 rounded-xl border border-line px-[18px] py-4">
      <span className="text-meta font-medium text-t3">{label}</span>
      {children}
      {detail && <span className="text-[12px] text-t3 ar:text-[12.5px]">{detail}</span>}
    </div>
  );
}

export const HEAD = "whitespace-nowrap px-3 py-2.5 text-start text-[12.5px] font-medium text-t3 first:ps-5 last:pe-5";
export const CELL = "px-3 py-3 text-start align-middle first:ps-5 last:pe-5";

/** A figure, a size, a code: it reads left to right and still stands at the column's start. */
export const Figure = ({ children, className }: { children: ReactNode; className?: string }) =>
  <span dir="ltr" className={cn("whitespace-nowrap tabular-nums", className)}>{children}</span>;

const SORTS_ON_PHONE = "max-[760px]:[&_thead]:not-sr-only max-[760px]:[&_thead]:block max-[760px]:[&_thead]:border-b! max-[760px]:[&_thead_tr]:flex max-[760px]:[&_thead_tr]:flex-wrap max-[760px]:[&_thead_tr]:gap-x-4 max-[760px]:[&_thead_tr]:gap-y-2 max-[760px]:[&_thead_tr]:px-4! max-[760px]:[&_thead_tr]:py-2.5 max-[760px]:[&_th]:p-0!";

/**
 * A table of the page. Where the card is narrower it scrolls sideways inside the card, with the fades that say so; on a
 * phone its rows are cards (PHONE_CARDS), so a cell carries its column's name in `data-label`. `sorts`: the heads are
 * sort buttons, which a phone keeps, in a line above the cards.
 */
export function StatusTable({ label, head, sorts, children }: { label: string; head: ReactNode; sorts?: boolean; children: ReactNode }) {
  const [scroller, edges] = useScrollEdges<HTMLDivElement>();
  return (
    <div className="scroll-x-frame" {...edgeAttributes(edges)}>
      <div ref={scroller} role="group" aria-label={label} tabIndex={0}
        className="scroll-x-visible overflow-x-auto focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-primary">
        <table role="table" aria-label={label} className={cn("border-collapse text-[13px] text-t1 max-[760px]:[&_td:empty]:hidden max-[760px]:[&_td_*]:whitespace-normal!", PHONE_CARDS, sorts && SORTS_ON_PHONE)}>
          <thead role="rowgroup" className="border-b border-line bg-soft"><tr role="row">{head}</tr></thead>
          <tbody role="rowgroup" className="divide-y divide-line">{children}</tbody>
        </table>
      </div>
    </div>
  );
}

/** The "24 hours / 7 days / 30 days" switch above the charts. */
export function RangeSwitch({ value, onChange }: { value: ChartRange; onChange: (range: ChartRange) => void }) {
  const tx = useBoardText();
  return (
    <SegmentedControl label={tx("Chart range")} value={value} onValueChange={(range) => onChange(range as ChartRange)}
      options={(Object.keys(RANGE_LABELS) as ChartRange[]).map((range) => ({ value: range, label: tx(RANGE_LABELS[range]) }))} />
  );
}
