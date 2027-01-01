import type { Language } from "@/i18n/core";
import { statusText } from "@/i18n/statusRows";
import { formatExact, formatExactIn, formatRelative } from "@/lib/datetime";

import type { AlertCounts, Badge, ChartRange, HealthState, Limits, Source, StatusTab, ValueRow } from "./statusApi";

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

/**
 * The six states of design/observability.md §4, one list for the fleet table, its filter and the server page. They say
 * whether the server answers the outside probe and its agent reports, not whether every value is fine: an "Up" server
 * can carry a critical alert (a failed backup), which the "Worst alert" indicator next to it shows.
 */
export const STATE_LABELS: Record<HealthState, string> = {
  ok: "Up",
  degraded: "Degraded",
  down: "Down",
  silent: "Agent silent",
  maintenance: "Maintenance",
  unknown: "Unknown",
};

/** "2 min ago" (or "in 2 min"), from the server's clock (`now`) so a wrong browser clock cannot skew it. */
export const ago = formatRelative;

export const SOURCES: Record<Source, string> = { probe: "external probe", agent: "server agent", panel: "panel records" };

/** "limits: warning 80, critical 95 (lower is worse)", or "" when the value has no limit. */
export function LIMITS_TEXT(limits: Limits, language: Language = "en"): string {
  const unit = limits.unit === "%" ? "" : limits.unit === "count" || limits.unit === "flag" || limits.unit === "ratio" ? "" : ` ${limits.unit}`;
  const parts = [];
  const arabic = language === "ar";
  if (limits.warning !== null) parts.push(`${arabic ? "تحذير" : "warning"} ${statusText(`${limits.warning}${unit}`, language)}`);
  if (limits.critical !== null) parts.push(`${arabic ? "حرج" : "critical"} ${statusText(`${limits.critical}${unit}`, language)}`);
  if (arabic) return parts.length ? `الحدود: ${parts.join("، ")}${limits.lower_is_worse ? " (الأقل أسوأ)" : ""}` : "";
  return parts.length ? `limits: ${parts.join(", ")}${limits.lower_is_worse ? " (lower is worse)" : ""}` : "";
}

/** States in which the agent's last values are no longer current (the server is down, or its agent silent). */
export const OUT_OF_TOUCH: HealthState[] = ["down", "silent"];

/** A value row is stale when its source is, or when it is an agent value of a server that is down or silent. */
export function isStale(row: ValueRow, state: HealthState): boolean {
  if (row.source === "panel") return false;
  return !row.fresh || (row.source === "agent" && OUT_OF_TOUCH.includes(state));
}

/** The worst severity of a server's open alerts, or null for none. */
export function worstSeverity(alerts: Pick<AlertCounts, "critical" | "warning">): "critical" | "warning" | null {
  return alerts.critical > 0 ? "critical" : alerts.warning > 0 ? "warning" : null;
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

/** "7 Dec 2026, 14:55" in Cairo time, or "—". */
export function when(value: string | null): string {
  return formatExact(value);
}

/** The client's stage; its own words here, as the finance page keeps "UAT" in Arabic too. */
export const STAGE_TEXT: Record<string, string> = { uat: "UAT · state", live: "Live" };

// --- money ---------------------------------------------------------------------------------------------------------

/** "USD 1,234.50": an amount the server sent as a decimal string, with its currency first. */
export function money(amount: string, currency: string): string {
  const match = /^(-?)(\d+)(?:\.(\d+))?$/.exec(amount.trim());
  if (!match) return `${currency} ${amount}`;
  const whole = match[2]!.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  const cents = (match[3] ?? "").padEnd(2, "0");
  return `${currency} ${match[1]}${whole}.${cents}`;
}

/** An amount as whole cents (decimal strings are added as integers, never as floats); null when it is not a number. */
function cents(amount: string): bigint | null {
  const match = /^(-?)(\d+)(?:\.(\d{1,2}))?$/.exec(amount.trim());
  if (!match) return null;
  const value = BigInt(match[2]!) * 100n + BigInt((match[3] ?? "").padEnd(2, "0"));
  return match[1] ? -value : value;
}

/**
 * One subtotal per currency, sorted by currency: "USD 120.00 · EUR 45.00" is never added into one number, because the
 * panel looks up no exchange rate (decision 18: no new outbound destination).
 */
export function totalsByCurrency(items: { amount: string; currency: string }[]): { currency: string; amount: string }[] {
  const sums = new Map<string, bigint>();
  for (const item of items) {
    const value = cents(item.amount);
    if (value === null) continue;
    sums.set(item.currency, (sums.get(item.currency) ?? 0n) + value);
  }
  return [...sums.entries()].sort(([a], [b]) => a.localeCompare(b)).map(([currency, total]) => {
    const negative = total < 0n;
    const absolute = negative ? -total : total;
    return { currency, amount: `${negative ? "-" : ""}${absolute / 100n}.${String(absolute % 100n).padStart(2, "0")}` };
  });
}

export const PERIOD_LABELS: Record<string, string> = { month: "monthly", year: "yearly" };

/** A features file's version: the signer numbers a file with the second it was signed, so it is shown as that Cairo time. */
export function fileVersion(version: number, language: Language): string {
  return version > 1_000_000_000 ? formatExactIn(new Date(version * 1000).toISOString(), language) : String(version);
}
