import { validRange } from "@/lib/period";

import { LOGGED_KINDS, OUTCOMES } from "../codes";
import type { FeedFilters } from "../crmApi";

export const FEED_FILTERS = ["period", "from", "to", "seller", "kind", "outcome", "stage"] as const;
export type FeedFilter = (typeof FEED_FILTERS)[number];
export type FeedValues = Record<FeedFilter, string>;

export const FEED_PERIODS = [
  { value: "today", name: "Today · control" }, { value: "yesterday", name: "Yesterday" }, { value: "7d", name: "7 days" },
  { value: "30d", name: "30 days" }, { value: "custom", name: "Custom · control" },
] as const;

/** What people log, then the moves made without an action, which the default list leaves out. */
export const FEED_KINDS = [
  { value: "call", name: "Call · state" }, { value: "whatsapp", name: "WhatsApp" }, { value: "meeting", name: "Meeting" }, { value: "demo", name: "Demo" },
  { value: "note", name: "Note" }, { value: "stage_changed", name: "Stage move" },
] as const;

export function resultsOf(kind: string): string[] {
  if (kind) return OUTCOMES[kind] ?? [];
  return [...new Set(LOGGED_KINDS.flatMap((one) => OUTCOMES[one] ?? []))];
}

const dayBefore = (day: string) => new Date(Date.parse(`${day}T00:00:00Z`) - 86_400_000).toISOString().slice(0, 10);

/** The period the address holds, and what the server is asked for: it knows no "today", so that is a range of one day. */
export function feedPeriod({ period, from, to }: Pick<FeedValues, "period" | "from" | "to">, today: string): { name: string; asked: Pick<FeedFilters, "period" | "from" | "to"> } {
  if (period === "today") return { name: period, asked: { period: "custom", from: today, to: today } };
  if (period === "yesterday") return { name: period, asked: { period: "custom", from: dayBefore(today), to: dayBefore(today) } };
  if (period === "custom" && validRange(from, to, today)) return { name: period, asked: { period, from, to } };
  return period === "30d" ? { name: period, asked: { period } } : { name: "7d", asked: { period: "7d" } };
}
