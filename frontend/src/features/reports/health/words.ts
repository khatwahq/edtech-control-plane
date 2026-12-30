import type { FilledText } from "@/pages/designV2/useBoardText";

import type { Fill } from "../kit/tones";
import type { Feature, HealthReason, HealthRow, HealthState } from "../reportsApi";
import { counted, DAYS, percentOf } from "../words";

export const STATE: Record<HealthState, { label: string; fill: Fill }> = {
  at_risk: { label: "At risk", fill: "bad" }, watch: { label: "Watch", fill: "warn" }, healthy: { label: "Healthy · report", fill: "ok" }, not_measured: { label: "Not measured", fill: "pale" },
};
export const FEATURE: Record<Feature, string> = { courses: "Courses · report", exams: "Exams · report", video_questions: "Video questions", payments: "Online payment", khatwa_ai: "Khatwa AI" };
/** The names of the features the server lists as in no report. */
export const UNREPORTED: Record<string, string> = { codes: "codes", community: "community", parents: "parents", certificates: "certificates" };

const REASON: Record<HealthReason, string> = {
  no_report: "No report, so we cannot score it", no_students: "It reports, but has no students yet", active_fell: "Active students fell {p} in 30 days",
  few_active: "Only {p} active in the week", invoice_late: "An invoice is late", growing: "Growing {p}", steady: "Steady use, and nothing is late",
};

/** Why a client is where it is: its most urgent reason, and a late invoice beside it when there is one. */
export function whyText(row: HealthRow, language: "en" | "ar", fill: FilledText): string {
  const say = (code: HealthReason) => fill(REASON[code], { p: percentOf(Math.abs((code === "few_active" ? row.active_share_bp : row.growth_bp) ?? 0)) });
  const [first, ...rest] = row.reasons;
  if (!first) return "";
  return rest.includes("invoice_late") ? `${say(first)}${language === "ar" ? "، و" : ". "}${say("invoice_late")}` : say(first);
}

/** "Today", "9 days ago"; for a report of a day in the past, the server's `as_of`, the gap is up to that day. */
export function daysSince(day: string, asOf: string): number {
  return Math.max(0, Math.round((Date.parse(`${asOf}T00:00:00Z`) - Date.parse(`${day}T00:00:00Z`)) / 86_400_000));
}
export const sinceText = (days: number, language: "en" | "ar", fill: FilledText) => fill("{days} ago · report", { days: counted(days, language, DAYS) });
