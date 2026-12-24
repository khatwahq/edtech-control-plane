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

/** Alerts without a kind (the Today preview) stay individual. */
function groupAlerts(alerts: TodayAlert[]): TodayAlert[][] {
  const groups = new Map<string, TodayAlert[]>();
  for (const alert of alerts) {
    const key = alert.kind ? `kind:${alert.kind}` : `id:${alert.id}`;
    const group = groups.get(key);
    if (group) group.push(alert);
    else groups.set(key, [alert]);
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
    const grouped = rows.length > 1;
    const status = rows.reduce((worst, alert) => {
      const candidate = SEVERITY_STATUS[alert.severity];
      return RANK[candidate] < RANK[worst] ? candidate : worst;
    }, SEVERITY_STATUS[first.severity]);
    items.push({
      key: grouped ? `alert:kind:${first.kind}` : `alert:id:${first.id}`, kind: "alert", rows, status,
      at: Math.min(...rows.map((alert) => wallOfInstant(alert.opened_at))), time: formatClock(first.opened_at),
      open: grouped ? "/alerts" : first.link || "/alerts",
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

/** Keep the Today preview's severity and recency priority when choosing which grouped rows to show. */
export function alertPreview(items: Extract<Item, { kind: "alert" }>[]) {
  const limit = 8;
  return new Set([...items].sort((a, b) => {
    const rank = RANK[a.status] - RANK[b.status];
    if (rank !== 0) return rank;
    // The Alerts API lists newest first, so the first member is the newest in the group.
    const newest = Date.parse(b.rows[0]!.opened_at) - Date.parse(a.rows[0]!.opened_at);
    return newest || a.rows[0]!.id.localeCompare(b.rows[0]!.id);
  }).slice(0, limit));
}

export type Filter = "all" | Kind;

export const FILTER_OF_KIND: Record<Kind, Filter> = { followUp: "followUp", money: "money", alert: "alert", onboarding: "onboarding" };

/** The full section counts, with each known group of alerts counted once. */
export function totals(sections: Today["sections"], alertRows: number): Record<Kind, number | null> {
  return {
    followUp: sections.follow_ups?.count ?? null,
    money: sections.invoices?.count ?? null,
    alert: sections.alerts ? alertRows + Math.max(0, sections.alerts.count - sections.alerts.results.length) : null,
    onboarding: sections.onboardings?.count ?? null,
  };
}

/** How many rows of each kind the read listed (a section lists at most a few; the rest is behind "see all"). */
export function listed(sections: Today["sections"], alertRows: number): Record<Kind, number> {
  return {
    followUp: sections.follow_ups?.results.length ?? 0,
    money: sections.invoices?.results.length ?? 0,
    alert: alertRows,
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
