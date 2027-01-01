import type { FleetRow } from "@/features/status/statusApi";
import { formatInstantDayShortIn } from "@/lib/datetime";

export type ServerHealthWord = "running" | "warning" | "down" | "maintenance" | "unknown";
export type ServerRole = "production" | "staging" | "none";
export const HEALTHS: ServerHealthWord[] = ["running", "warning", "down", "maintenance", "unknown"];

/** What the health word needs; the last two only where the answer carries them. */
export interface HealthFacts { status: string; state: FleetRow["state"]; alerts?: { critical: number; warning: number; info?: number }; probe_fresh?: boolean }

/** One word for a server, by the same rule as the client's health (backend monitoring.client_health._status): an open alert is a warning, and "Running" needs a recent check. */
export function healthOf(row: HealthFacts): ServerHealthWord {
  if (row.status === "maintenance" || row.state === "maintenance") return "maintenance";
  if (row.state === "down") return "down";
  if (row.state === "degraded" || row.state === "silent" || row.alerts?.critical || row.alerts?.warning) return "warning";
  return row.state === "ok" && row.probe_fresh !== false ? "running" : "unknown";
}

/** Its client's stage: Live is production, UAT is staging; no client, no role. */
export const roleOf = (row: FleetRow): ServerRole => (row.stage === "live" ? "production" : row.stage === "uat" ? "staging" : "none");

const gb = (mb: number) => `${Number((mb / 1024).toFixed(1))} GB`;

/** "8 vCPU · 24 GB · 400 GB"; a part nobody entered is left out. */
export const specsOf = (row: Pick<FleetRow, "vcpu" | "ram_mb" | "disk_gb">) =>
  [row.vcpu != null && `${row.vcpu} vCPU`, row.ram_mb != null && gb(row.ram_mb), row.disk_gb != null && `${row.disk_gb} GB`].filter(Boolean).join(" · ");

type Lang = "en" | "ar";
const UNITS = {
  minute: { en: "min", ar: ["دقيقة", "دقيقتين", "دقايق", "دقيقة"] },
  hour: { en: "h", ar: ["ساعة", "ساعتين", "ساعات", "ساعة"] },
  day: { en: "day", ar: ["يوم", "يومين", "أيام", "يوم"] },
} as const;

/** "3 h", "2 days"; "3 ساعات", "يومين". */
export function amountOf(n: number, unit: keyof typeof UNITS, language: Lang): string {
  if (language !== "ar") return `${n} ${UNITS[unit].en}${unit === "day" && n !== 1 ? "s" : ""}`;
  const [one, two, few, many] = UNITS[unit].ar;
  if (n === 1) return one;
  if (n === 2) return two;
  return `${n} ${n % 100 >= 3 && n % 100 <= 10 ? few : many}`;
}

/** How long ago, in the one unit a person would say. */
export function agoOf(value: string, now: string, language: Lang): string {
  const minutes = Math.max(0, Math.floor((new Date(now).getTime() - new Date(value).getTime()) / 60_000));
  const said = minutes < 60 ? amountOf(Math.max(1, minutes), "minute", language) : minutes < 1440 ? amountOf(Math.floor(minutes / 60), "hour", language) : amountOf(Math.floor(minutes / 1440), "day", language);
  return language === "ar" ? `من ${said}` : `${said} ago`;
}

/** The line under the health: when it last reported, or since when it is in maintenance. */
export function healthNote(row: FleetRow, now: string, language: Lang): string {
  const ar = language === "ar";
  const health = healthOf(row);
  if (health === "maintenance") return row.since ? (ar ? `في الصيانة من ${formatInstantDayShortIn(row.since, "ar")}` : `since ${formatInstantDayShortIn(row.since, "en")}`) : "";
  if (row.last_report_at) return ar ? `آخر تقرير ${agoOf(row.last_report_at, now, "ar")}` : `last report ${agoOf(row.last_report_at, now, "en")}`;
  if (row.status === "planned") return ar ? "لسه متجهّزش" : "not set up yet";
  return ar ? "مفيش تقارير لسه" : "no reports yet";
}

/** The certificate's days: red once expired, amber in its last two weeks (when the TLS alert opens). */
export function certificateOf(days: number | null, language: Lang): { text: string; tone: "ok" | "warn" | "bad" | "none" } {
  const ar = language === "ar";
  if (days === null) return { text: "—", tone: "none" };
  if (days < 0) return { text: ar ? "منتهية" : "expired", tone: "bad" };
  if (days === 0) return { text: ar ? "بتنتهي النهارده" : "ends today", tone: "bad" };
  return { text: ar ? `بعد ${amountOf(days, "day", "ar")}` : `in ${amountOf(days, "day", "en")}`, tone: days < 14 ? "warn" : "ok" };
}

/** "8 servers"; "سيرفر واحد", "سيرفرين", "8 سيرفرات", "11 سيرفر". */
export function serversOf(n: number, language: Lang): string {
  if (language !== "ar") return `${n} ${n === 1 ? "server" : "servers"}`;
  if (n === 1) return "سيرفر واحد";
  if (n === 2) return "سيرفرين";
  return `${n} ${n % 100 >= 3 && n % 100 <= 10 ? "سيرفرات" : "سيرفر"}`;
}

/** Label, client or address; case does not matter. */
export function matches(row: FleetRow, search: string): boolean {
  const sought = search.trim().toLowerCase();
  return !sought || [row.label, row.client_name ?? "", row.address].some((text) => text.toLowerCase().includes(sought));
}
