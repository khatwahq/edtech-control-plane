import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";

import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

import { RANGE_LABELS, sourceLine, STATE_LABELS } from "./format";
import type { Badge, ChartRange, HealthState, ValueRow } from "./statusApi";

/** A badge's look: the CRM's soft notice colours (text, surface, edge) and a dot of the same family. */
const BADGE_LOOK: Record<Badge, { label: string; pill: string; dot: string }> = {
  healthy: { label: "healthy", pill: "bg-green-50 text-green-700 border-green-200", dot: "bg-green-500" },
  warning: { label: "warning", pill: "bg-amber-50 text-amber-800 border-amber-200", dot: "bg-amber-500" },
  critical: { label: "critical", pill: "bg-red-50 text-red-700 border-red-200", dot: "bg-red-500" },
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

const STATE_BADGE: Record<HealthState, Badge> = {
  ok: "healthy",
  degraded: "warning",
  down: "critical",
  silent: "warning",
  maintenance: "muted",
  unknown: "stale",
};

export function StateBadge({ state, className }: { state: HealthState; className?: string }) {
  const look = BADGE_LOOK[STATE_BADGE[state] ?? "stale"];
  return (
    <span className={cn("inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium whitespace-nowrap", look.pill, className)}>
      <span aria-hidden="true" className={cn("h-1.5 w-1.5 rounded-full", look.dot)} />
      {STATE_LABELS[state] ?? state}
    </span>
  );
}

/** The rows of a section: name, detail line and source line on the left, value and badge on the right. */
export function ValueRows({ rows, now, label }: { rows: ValueRow[]; now: string; label: string }) {
  return (
    <ul aria-label={label} className="divide-y divide-border">
      {rows.map((row) => (
        <li key={row.key} aria-label={row.name} className="flex items-start justify-between gap-4 px-5 py-3.5">
          <div className="min-w-0">
            <p className="text-sm font-semibold text-gray-900">{row.name}</p>
            {row.detail && <p className="mt-0.5 text-sm text-gray-600 break-words">{row.detail}</p>}
            <p className="mt-0.5 text-xs text-gray-500">{sourceLine(row, now)}</p>
          </div>
          <div className="flex shrink-0 items-center gap-3">
            <span className="text-sm font-semibold text-gray-900 tabular-nums" dir="ltr">{row.value}</span>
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
  subtitle?: string;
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
          <div className="rounded-lg bg-brand-soft p-2 text-primary"><Icon aria-hidden="true" className="h-5 w-5" /></div>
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
