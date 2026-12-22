import type { Status } from "@/components/ds/Dot";
import type { Severity } from "@/features/alerts/alertsApi";
import { shortTime } from "@/features/crm/format";
import { cairoToday, formatClock } from "@/lib/datetime";

import type { Today, TodayAlert, TodayFollowUp, TodayInvoice, TodayOnboarding } from "./todayApi";

export type Kind = "followUp" | "money" | "alert" | "onboarding";

/** One row of the "Needs you" list: a follow-up, an overdue invoice, a group of alerts or an onboarding. */
export type Item =
  | (Base & { kind: "followUp"; row: TodayFollowUp; overdueMs: number; overdueDays: number })
  | (Base & { kind: "money"; row: TodayInvoice })
  | (Base & { kind: "alert"; rows: TodayAlert[] })
  | (Base & { kind: "onboarding"; row: TodayOnboarding });

interface Base {
  key: string;
  status: Status;
  /** When it is due, as milliseconds, to order rows of the same severity; null (no due time) goes last. */
  at: number | null;
  /** The mono time column: a clock time, a day ("07/12") or "—". */
  time: string;
  /** Where Enter and "O" take you. */
  open: string;
}

const SEVERITY_STATUS: Record<Severity, Status> = { critical: "danger", warning: "warning", info: "neutral" };
const RANK: Record<Status, number> = { danger: 0, warning: 1, success: 2, neutral: 3 };

/** A Cairo wall-clock day and time as one number (the same zone on both sides, so only the difference is meaningful). */
function wallMs(day: string, time: string | null): number {
  return Date.parse(`${day}T${time ? shortTime(time) : "00:00"}:00Z`);
}

/** The Cairo wall clock now, on the same scale as `wallMs`. */
export function nowWallMs(now: Date): number {
  return wallMs(cairoToday(now), formatClock(now.toISOString()));
}

/** An instant on the same Cairo wall-clock scale as `wallMs`. */
function wallOfInstant(iso: string): number {
  const at = new Date(iso);
  return wallMs(cairoToday(at), formatClock(at.toISOString()));
}

/** "07/12": a past day in the time column (a word would not belong in the mono face). */
function dayColumn(day: string): string {
  const [, month, date] = day.split("-");
  return `${date}/${month}`;
}

/**
 * Alerts of the same kind and the same target collapse into one row with a count. The Today read gives the text of each
 * alert (it names its target) and its subject type and severity, so rows with all three the same are one group.
 */
export function groupAlerts(alerts: TodayAlert[]): TodayAlert[][] {
  const groups = new Map<string, TodayAlert[]>();
  for (const alert of alerts) {
    const key = `${alert.severity}|${alert.subject_type}|${alert.text}`;
    groups.set(key, [...(groups.get(key) ?? []), alert]);
  }
  return [...groups.values()];
}

/** Every row of every section as one list, ordered by severity, then by when it is due. */
export function buildItems(sections: Today["sections"], now: Date): Item[] {
  const today = cairoToday(now);
  const wallNow = nowWallMs(now);
  const items: Item[] = [];

  for (const row of sections.follow_ups?.results ?? []) {
    const due = wallMs(row.due_on, row.due_time);
    const overdueMs = Math.max(0, wallNow - due);
    const overdueDays = row.due_on < today ? Math.max(1, Math.round((wallMs(today, null) - wallMs(row.due_on, null)) / 86_400_000)) : 0;
    items.push({
      key: `followUp:${row.id}`, kind: "followUp", row, overdueMs, overdueDays,
      status: row.status === "overdue" ? "danger" : "neutral",
      at: due,
      time: row.due_on === today ? (row.due_time ? shortTime(row.due_time) : "—") : dayColumn(row.due_on),
      open: `/crm/leads/${encodeURIComponent(row.prospect)}`,
    });
  }

  for (const row of sections.invoices?.results ?? []) {
    items.push({
      key: `money:${row.id}`, kind: "money", row, status: "warning", at: wallMs(row.due_on, null), time: "—",
      open: `/finance/contracts/${encodeURIComponent(row.client.id)}?tab=invoices`,
    });
  }

  for (const rows of groupAlerts(sections.alerts?.results ?? [])) {
    const first = rows[0]!;
    items.push({
      key: `alert:${rows.map((alert) => alert.id).join(",")}`, kind: "alert", rows, status: SEVERITY_STATUS[first.severity],
      at: Math.min(...rows.map((alert) => wallOfInstant(alert.opened_at))), time: formatClock(first.opened_at), open: first.link || "/alerts",
    });
  }

  for (const row of sections.onboardings?.results ?? []) {
    items.push({
      key: `onboarding:${row.id}`, kind: "onboarding", row, status: "neutral", at: null, time: "—", open: `/onboarding/${encodeURIComponent(row.id)}`,
    });
  }

  // severity first, then the time due (earliest first, no time last); the sort is stable, so ties keep the sections' order
  return items.map((item, index) => ({ item, index })).sort((a, b) => {
    const rank = RANK[a.item.status] - RANK[b.item.status];
    if (rank !== 0) return rank;
    if (a.item.at !== b.item.at) {
      if (a.item.at === null) return 1;
      if (b.item.at === null) return -1;
      return a.item.at - b.item.at;
    }
    return a.index - b.index;
  }).map(({ item }) => item);
}

export type Filter = "all" | Kind;

export const FILTER_OF_KIND: Record<Kind, Filter> = { followUp: "followUp", money: "money", alert: "alert", onboarding: "onboarding" };

/** What each filter counts: the section's full count (not only the rows listed). */
export function totals(sections: Today["sections"]): Record<Kind, number | null> {
  return {
    followUp: sections.follow_ups?.count ?? null,
    money: sections.invoices?.count ?? null,
    alert: sections.alerts?.count ?? null,
    onboarding: sections.onboardings?.count ?? null,
  };
}

/** How many rows of each kind the read listed (a section lists at most a few; the rest is behind "see all"). */
export function listed(sections: Today["sections"]): Record<Kind, number> {
  return {
    followUp: sections.follow_ups?.results.length ?? 0,
    money: sections.invoices?.results.length ?? 0,
    alert: sections.alerts?.results.length ?? 0,
    onboarding: sections.onboardings?.results.length ?? 0,
  };
}

/** What a row looked like when it was read: the versions its write would send. A write that landed changes it. */
export function stampOf(item: Item): string {
  if (item.kind === "followUp") return `${item.row.id}:${item.row.version}`;
  if (item.kind === "alert") return item.rows.map((alert) => `${alert.id}:${alert.version}`).join(",");
  return item.key;
}

/** When a group of alerts opened, as the list and the rail both say it: the earliest alert of the group. */
export function openedMs(rows: TodayAlert[]): number {
  return Math.min(...rows.map((alert) => Date.parse(alert.opened_at)));
}
