import type { AuditEvent } from "./auditApi";

const MAX_TEXT = 200;
const NOT_SHOWN = "(not shown)";

function clip(text: string): string {
  return text.length > MAX_TEXT ? `${text.slice(0, MAX_TEXT)}…` : text;
}

function scalar(value: unknown): string | null {
  if (value === null) return "none";
  if (typeof value === "string") return clip(value);
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  return null;
}

/**
 * An event's `details` as [key, text] pairs, for React to render as escaped text (never as HTML). Scalars and lists
 * of scalars are shown; anything else (a nested object, a list of objects) is "(not shown)" rather than dumped as
 * raw JSON. Anything that is not a plain object gives no pairs.
 */
export function detailEntries(details: unknown): [string, string][] {
  if (typeof details !== "object" || details === null || Array.isArray(details)) return [];
  return Object.entries(details as Record<string, unknown>).map(([key, value]) => {
    if (Array.isArray(value)) {
      const items = value.map(scalar);
      if (items.some((item) => item === null)) return [clip(key), NOT_SHOWN];
      return [clip(key), items.length ? clip(items.join(", ")) : "none"];
    }
    return [clip(key), scalar(value) ?? NOT_SHOWN];
  });
}

function text(value: unknown): string {
  return typeof value === "string" ? value : typeof value === "number" ? String(value) : "";
}

/** One row as the page shows it, whatever the server sent: a missing or wrongly typed field becomes "". */
export interface AuditRow {
  key: string;
  createdAt: string;
  actorId: string;
  actorLabel: string;
  action: string;
  targetType: string;
  targetId: string;
  outcome: string;
  requestId: string;
  details: [string, string][];
}

export function toRow(event: Partial<AuditEvent> | null | undefined, index: number): AuditRow {
  const value = (event ?? {}) as Record<string, unknown>;
  return {
    key: text(value.seq) || `row-${index}`,
    createdAt: text(value.created_at),
    actorId: text(value.actor_id),
    actorLabel: text(value.actor_label),
    action: text(value.action),
    targetType: text(value.target_type),
    targetId: text(value.target_id),
    outcome: text(value.outcome),
    requestId: text(value.request_id),
    details: detailEntries(value.details),
  };
}

/** A day from a date input (yyyy-mm-dd) as the start or end of that day in the browser's time zone, in ISO 8601. */
export function dayBoundary(day: string, end: boolean): string {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(day);
  if (!match) return "";
  const [year, month, date] = [Number(match[1]), Number(match[2]), Number(match[3])];
  const moment = end ? new Date(year, month - 1, date, 23, 59, 59, 999) : new Date(year, month - 1, date);
  return Number.isNaN(moment.getTime()) ? "" : moment.toISOString();
}
