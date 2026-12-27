import type { Counts } from "../crmApi";

export const LEAD_FILTERS = [
  "search", "stage", "assignee", "source", "subject", "next", "lost_reason", "include_closed", "never_contacted", "priority",
  "created_from", "created_to", "activity_from", "activity_to", "sort", "view", "hide",
] as const;
export type LeadFilter = (typeof LEAD_FILTERS)[number];
export type LeadValues = Record<LeadFilter, string>;

/** What the filter menu holds; the rest has its own place on the toolbar. */
export const MENU_FILTERS = ["next", "priority", "source", "subject", "lost_reason", "include_closed", "created_from", "created_to", "activity_from", "activity_to"] as const;
export type MenuFilter = (typeof MENU_FILTERS)[number];
export type MenuValues = Record<MenuFilter, string>;

/** What the server is asked: all but how the page shows it (the board or the list, the hidden columns). */
export function askedOf(values: LeadValues): Omit<LeadValues, "view" | "hide"> {
  const asked: Partial<LeadValues> = { ...values };
  delete asked.view;
  delete asked.hide;
  return asked as Omit<LeadValues, "view" | "hide">;
}

export type LeadView = "all" | "mine" | "today" | "overdue" | "never";
/** The board's five views, with the count the server gives each. */
export const LEAD_VIEWS: { value: LeadView; name: string; count: keyof Counts }[] = [
  { value: "all", name: "All", count: "open" }, { value: "mine", name: "Mine", count: "mine" }, { value: "today", name: "Follow up today", count: "due_today" },
  { value: "overdue", name: "Overdue", count: "overdue" }, { value: "never", name: "Never contacted", count: "never_contacted" },
];

export function viewOf({ assignee, next, never_contacted }: LeadValues): LeadView {
  if (never_contacted) return "never";
  if (next === "today" || next === "overdue") return next;
  return assignee === "me" ? "mine" : "all";
}

/** What choosing a view changes; a person chosen under Owner stays, "me" goes with its own view. */
export function viewFilter(view: LeadView, { assignee }: LeadValues): Partial<LeadValues> {
  return {
    never_contacted: view === "never" ? "true" : "", next: view === "today" || view === "overdue" ? view : "",
    assignee: view === "mine" ? "me" : assignee === "me" ? "" : assignee,
  };
}

/** The menu's filters in use: a range counts once, and a next step chosen as a view is the view's. */
export function activeMenu(values: MenuValues): number {
  const { created_from, created_to, activity_from, activity_to, next, ...rest } = values;
  return [created_from || created_to, activity_from || activity_to, ["none", "upcoming", "due"].includes(next), ...Object.values(rest)].filter(Boolean).length;
}
