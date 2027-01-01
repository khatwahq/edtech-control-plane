export type LeadColumn = "phone" | "stage" | "next" | "action" | "said" | "priority" | "owner" | "source" | "subject" | "created";

/** The board's columns after the lead's name, with their widths; `sort` is the server's own name for it. */
export const LEAD_COLUMNS: { id: LeadColumn; head: string; width: number; sort?: string }[] = [
  { id: "phone", head: "Phone", width: 164 },
  { id: "stage", head: "Stage", width: 128 },
  { id: "next", head: "Next follow-up", width: 164, sort: "next_follow_up" },
  { id: "action", head: "Last action", width: 146, sort: "last_activity_at" },
  { id: "said", head: "What was said", width: 310 },
  { id: "priority", head: "Priority", width: 92, sort: "priority" },
  { id: "owner", head: "Owner · section", width: 166 },
  { id: "source", head: "Source", width: 120 },
  { id: "subject", head: "Subject", width: 140 },
  { id: "created", head: "Came in", width: 96, sort: "created_at" },
];
export const ALL_LEAD_COLUMNS = LEAD_COLUMNS.map((column) => column.id);
export const NAME_WIDTH = 172, CHECK_WIDTH = 40, LOG_WIDTH = 104;
/** What the list opens on: the next step first, the late ones at the top. */
export const DEFAULT_SORT = "next_follow_up";

/** A header's click: up, then down, then back to the list's own order. High priority and the newest lead come first. */
export function nextSort(current: string, name: string): string {
  const first = name === "priority" || name === "created_at" || name === "last_activity_at" ? `-${name}` : name;
  const second = first === name ? `-${name}` : name;
  return current === first ? second : current === second ? "" : first;
}
