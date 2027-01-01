import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";

import { Button } from "@/components/ui/button";
import { SEVERITY_LOOK } from "@/components/ui/severity";
import { StatusBadge, type BadgeTone } from "@/components/ui/status-badge";
import { RelativeTime } from "@/components/ui/when";
import { cn } from "@/lib/utils";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { isStale, LIMITS_TEXT, RANGE_LABELS, SOURCES, STATE_LABELS } from "./format";
import type { Badge, ChartRange, HealthState, ValueRow } from "./statusApi";

/**
 * A badge's look: warning and critical are the severity colours (solid amber, solid red: components/ui/severity-badge),
 * the others the CRM's soft notice colours (text, surface, edge) with a dot of the same family.
 */
const BADGE_LOOK: Record<Badge, { label: string; pill: string; dot: string }> = {
  healthy: { label: "healthy", pill: "bg-green-50 text-green-700 border-green-200", dot: "bg-green-500" },
  warning: { label: "warning", pill: SEVERITY_LOOK.warning.pill, dot: SEVERITY_LOOK.warning.dot },
  critical: { label: "critical", pill: SEVERITY_LOOK.critical.pill, dot: SEVERITY_LOOK.critical.dot },
  stale: { label: "stale", pill: "bg-gray-50 text-gray-600 border-gray-200", dot: "bg-gray-400" },
  muted: { label: "muted", pill: "bg-blue-50 text-blue-700 border-blue-200", dot: "bg-blue-400" },
};

export function ValueBadge({ badge, className }: { badge: Badge; className?: string }) {
  const look = BADGE_LOOK[badge];
  return (
    <span className={cn("inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium whitespace-nowrap", look.pill, className)}>
      <span aria-hidden="true" className={cn("h-1.5 w-1.5 rounded-full", look.dot)} />
      {look.label}
    </span>
  );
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
  const limits = row.limits ? LIMITS_TEXT(row.limits) : "";
  return (
    <p className="mt-0.5 text-xs text-gray-500">
      Source: {SOURCES[row.source]}
      {row.source !== "panel" && <> · last check <RelativeTime value={row.checked_at} now={now} /> · {row.fresh ? "data fresh" : "data stale"}</>}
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
 * The rows of a section: name, detail line and source line on the left, value and badge on the right. A value the
 * agent or the probe measured is shown stale when its source is (`fresh` false), and an agent value is also stale
 * while the server is down or its agent silent.
 */
export function ValueRows({ rows, now, label, state }: { rows: ValueRow[]; now: string; label: string; state: HealthState }) {
  return (
    <ul aria-label={label} className="divide-y divide-border">
      {rows.map((row) => (
        <li key={row.key} aria-label={row.name} className="flex items-start justify-between gap-4 px-5 py-3.5">
          <div className="min-w-0">
            <p className="text-sm font-semibold text-gray-900">{row.name}</p>
            {row.detail && <p className="mt-0.5 text-sm text-gray-600 break-words">{row.detail}</p>}
            <SourceLine row={row} now={now} />
          </div>
          <div className="flex shrink-0 items-center gap-3">
            <MaybeStale stale={isStale(row, state)} at={row.checked_at} now={now} align="end" className="text-sm font-semibold text-gray-900 tabular-nums">
              <span dir="ltr">{row.value}</span>
            </MaybeStale>
            <ValueBadge badge={row.badge} />
          </div>
        </li>
      ))}
    </ul>
  );
}

/** A card of the page: an icon tile, a title and a sub-line, an optional badge or action, and its content. */
export function Section({ icon: Icon, title, subtitle, badge, action, children, id, className }: {
  icon: LucideIcon;
  title: string;
  subtitle?: ReactNode;
  badge?: Badge;
  action?: ReactNode;
  children: ReactNode;
  id: string;
  className?: string;
}) {
  return (
    <section aria-labelledby={id} className={cn("rounded-xl border border-border bg-white shadow-sm", className)}>
      <header className="flex items-start justify-between gap-3 border-b border-border px-5 py-4">
        <div className="flex items-start gap-3 min-w-0">
          <div className="rounded-lg bg-brand-soft p-2 text-primary-text"><Icon aria-hidden="true" className="h-5 w-5" /></div>
          <div className="min-w-0">
            <h2 id={id} className="text-base font-semibold text-gray-900">{title}</h2>
            {subtitle && <p className="text-xs text-gray-500">{subtitle}</p>}
          </div>
        </div>
        {action}
        {badge && <ValueBadge badge={badge} />}
      </header>
      {children}
    </section>
  );
}

/** The "24 hours / 7 days / 30 days" switch above the charts. */
export function RangeSwitch({ value, onChange }: { value: ChartRange; onChange: (range: ChartRange) => void }) {
  return (
    <div role="group" aria-label="Chart range" className="inline-flex rounded-md border border-border bg-tabs-surface p-0.5">
      {(Object.keys(RANGE_LABELS) as ChartRange[]).map((range) => (
        <Button key={range} type="button" variant="ghost" size="sm" aria-pressed={value === range} onClick={() => onChange(range)}
          className={cn("h-8 px-3 text-sm font-normal text-gray-600", value === range && "bg-white font-medium text-gray-900 shadow-sm hover:bg-white")}>
          {RANGE_LABELS[range]}
        </Button>
      ))}
    </div>
  );
}
