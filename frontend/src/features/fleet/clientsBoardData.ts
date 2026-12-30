import type { CSSProperties } from "react";

export type ColumnId = "client" | "stage" | "health" | "version" | "next" | "balance" | "support" | "updates" | "package" | "domain" | "created";

interface ColumnSpec { id: ColumnId; menu: string; head: string; width: string; align?: "end"; locked?: boolean; soon?: boolean }

/** The columns in the board's order (Next step and Balance due wait for the owner's rules, so they are drawn but cannot be chosen): the Columns menu lists them in this order and the grid uses these widths. */
export const COLUMNS: ColumnSpec[] = [
  { id: "client", menu: "Client", head: "Client", width: "minmax(0,1.3fr)", locked: true },
  { id: "stage", menu: "Stage", head: "Stage", width: "62px" },
  { id: "health", menu: "Health", head: "Health", width: "92px" },
  { id: "version", menu: "Version", head: "Version", width: "108px" },
  { id: "next", menu: "Next step", head: "Next step", width: "minmax(0,1.5fr)", soon: true },
  { id: "balance", menu: "Balance due", head: "Balance due", width: "108px", align: "end", soon: true },
  { id: "support", menu: "Support policy", head: "Support", width: "90px" },
  { id: "updates", menu: "Updates allowed", head: "Updates", width: "84px" },
  { id: "package", menu: "Package", head: "Package", width: "minmax(0,1fr)" },
  { id: "domain", menu: "Domain", head: "Domain", width: "minmax(0,1fr)" },
  { id: "created", menu: "Created", head: "Created", width: "96px" },
];
export const DEFAULT_COLUMNS: ColumnId[] = ["client", "stage", "health", "version", "package", "support", "updates"];
export const ALL_IDS = COLUMNS.map((column) => column.id);
export const byId = (id: ColumnId) => COLUMNS.find((column) => column.id === id)!;

/** On a narrow window these are said under the client's name. */
export const FOLDED: ColumnId[] = ["version", "package"];

/** The table's grid: a checkbox (only for a person who may select), the shown columns in the chosen order, the row menu. */
export function gridOf(order: ColumnId[], shown: ColumnId[], selectable: boolean, skeleton = false): CSSProperties {
  const cells = order.filter((id) => shown.includes(id)).map((id) => byId(id).width);
  const row = (columns: string[]) => [selectable ? "22px" : null, ...columns, skeleton ? null : "30px"].filter(Boolean).join(" ");
  const narrow = order.filter((id) => shown.includes(id) && !FOLDED.includes(id)).map((id) => byId(id).width);
  return { "--columns": row(cells), "--narrow": row(narrow), "--phone": row(["minmax(0,1fr)", shown.includes("stage") ? "auto" : ""].filter(Boolean)) } as CSSProperties;
}

export interface FilterDraft { stage: string; status: string; support_policy: string; kind: string; health: string; updates_blocked: string }

/** How many of the menu's filters are on: a stage or status counts once, each health on its own. */
export const activeFilters = (values: FilterDraft) => [values.stage || values.status, values.support_policy, values.kind, ...values.health.split(","), values.updates_blocked].filter(Boolean).length;

/** The page sizes of the footer; 50 is the server's own. */
export const PAGE_SIZES = ["10", "25", "50", "100"];
