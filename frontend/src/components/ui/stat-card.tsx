import type { LucideIcon } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router";

import { cn } from "@/lib/utils";

/**
 * A KPI card (adapted from the reference CRM's MetricCard): an icon, a label, a number from the server and a line of
 * detail. `value` undefined = still loading (a placeholder, never a made-up number). With `to`, the whole card links.
 */
export function StatCard({ icon: Icon, label, value, detail, tone = "primary", to }: {
  icon: LucideIcon;
  label: string;
  value: number | undefined;
  detail?: ReactNode;
  tone?: "primary" | "success" | "warning" | "error" | "info";
  to?: string;
}) {
  const tones = {
    primary: "bg-surface-soft text-primary",
    success: "bg-success-soft text-success",
    warning: "bg-warning-soft text-warning",
    error: "bg-error-soft text-error",
    info: "bg-info-soft text-info",
  };
  const body = (
    <>
      <div className="flex items-start justify-between gap-3">
        <p className="text-label font-medium text-ink-muted">{label}</p>
        <span className={cn("rounded-control p-2", tones[tone])}><Icon aria-hidden="true" className="h-4 w-4" /></span>
      </div>
      {value === undefined
        ? <div role="status" aria-label={`Loading ${label}`} className="mt-2 h-8 w-16 animate-pulse rounded-control bg-surface-soft" />
        : <p className="mt-1 font-brand text-h3 font-semibold text-ink">{value.toLocaleString()}</p>}
      {detail ? <div className="mt-1 text-caption text-ink-muted">{detail}</div> : null}
    </>
  );
  const box = "block rounded-card border border-border bg-surface p-5 shadow-card";
  return to
    ? <Link to={to} aria-label={value === undefined ? label : `${label}: ${value}`} className={cn(box, "hover:border-primary")}>{body}</Link>
    : <div className={box}>{body}</div>;
}
