import type { Badge, ChartRange, HealthState, Limits, Source, StatusTab, ValueRow } from "./statusApi";

export const TAB_LABELS: Record<StatusTab, string> = {
  overview: "Overview",
  infrastructure: "Infrastructure",
  database: "Database",
  app: "App performance",
  errors: "Errors",
  security: "Security",
  backups: "Backups",
  deploy: "Deploy",
  jobs: "Jobs and services",
  runtime: "Runtime",
  limits: "Alert limits",
};

/** The auto-refresh choices: off, 30 s, 1 min, 5 min. Each reads the panel's own API only. */
export const REFRESH_OPTIONS = [
  { value: "0", label: "Off" },
  { value: "30000", label: "30 s" },
  { value: "60000", label: "1 min" },
  { value: "300000", label: "5 min" },
];

export const STATE_LABELS: Record<HealthState, string> = {
  ok: "Healthy",
  degraded: "Degraded",
  down: "Down",
  silent: "Agent silent",
  maintenance: "Maintenance",
  unknown: "Unknown",
};

/** "2 min ago", from the server's clock (`now`) so a wrong browser clock cannot skew it. */
export function ago(at: string | null, now: string): string {
  if (!at) return "never";
  const seconds = Math.max(0, (new Date(now).getTime() - new Date(at).getTime()) / 1000);
  if (seconds < 60) return "just now";
  if (seconds < 5400) return `${Math.round(seconds / 60)} min ago`;
  if (seconds < 172_800) return `${Math.round(seconds / 3600)} h ago`;
  return `${Math.round(seconds / 86400)} days ago`;
}

const SOURCES: Record<Source, string> = { probe: "external probe", agent: "server agent", panel: "panel records" };

function limitText(limits: Limits): string {
  const unit = limits.unit === "%" ? "" : limits.unit === "count" || limits.unit === "flag" || limits.unit === "ratio" ? "" : ` ${limits.unit}`;
  const parts = [];
  if (limits.warning !== null) parts.push(`warning ${limits.warning}${unit}`);
  if (limits.critical !== null) parts.push(`critical ${limits.critical}${unit}`);
  return parts.length ? `limits: ${parts.join(", ")}${limits.lower_is_worse ? " (lower is worse)" : ""}` : "";
}

/** "Source: server agent · last check 2 min ago · data fresh · limits: warning 80, critical 95". */
export function sourceLine(row: ValueRow, now: string): string {
  const parts = [`Source: ${SOURCES[row.source]}`];
  if (row.source !== "panel") parts.push(`last check ${ago(row.checked_at, now)}`);
  if (row.source !== "panel") parts.push(row.fresh ? "data fresh" : "data stale");
  if (row.limits) {
    const text = limitText(row.limits);
    if (text) parts.push(text);
  }
  return parts.join(" · ");
}

/** The worst badge of some rows, for a section's header (stale and muted count as healthy here). */
export function worstBadge(rows: ValueRow[]): Badge {
  if (rows.some((row) => row.badge === "critical")) return "critical";
  if (rows.some((row) => row.badge === "warning")) return "warning";
  if (rows.length && rows.every((row) => row.badge === "stale")) return "stale";
  return "healthy";
}

export const RANGE_LABELS: Record<ChartRange, string> = { "24h": "24 hours", "7d": "7 days", "30d": "30 days" };

// --- number formatting for tables and charts ----------------------------------------------------------------------

export function bytes(value: number | null | undefined): string {
  if (value === null || value === undefined) return "—";
  const units: [string, number][] = [["TB", 2 ** 40], ["GB", 2 ** 30], ["MB", 2 ** 20], ["KB", 2 ** 10]];
  for (const [unit, scale] of units) if (Math.abs(value) >= scale) return `${trim(value / scale, 2)} ${unit}`;
  return `${Math.round(value)} B`;
}

export function trim(value: number, digits = 1): string {
  return Number(value.toFixed(digits)).toLocaleString("en-US", { maximumFractionDigits: digits });
}

export function percent(value: number | null | undefined, digits = 1): string {
  return value === null || value === undefined ? "—" : `${trim(value, digits)} %`;
}

export function millis(value: number | null | undefined): string {
  return value === null || value === undefined ? "—" : `${trim(value, value >= 100 ? 0 : 1)} ms`;
}

export function when(value: string | null): string {
  return value ? new Date(value).toLocaleString() : "—";
}
