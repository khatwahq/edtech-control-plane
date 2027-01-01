import type { Me } from "@/lib/api/api";
import type { ActivitySummary, CrmOptions, Feed, SalesToday, FollowUp, Prospect, ProspectDetail, Activity } from "@/features/crm/crmApi";
import type { FollowUpCounts, FollowUpReminders } from "@/features/crm/followUpsApi";

/** Invented CRM test data: "Sample Prospect" names and +20 100 000 xxxx numbers, never a real person's. */

export const PHONE = "+201000000001";
export const MASKED = "+20 10• ••• ••01";

export const OPTIONS: CrmOptions = {
  stages: [
    { id: "r1", version: 1, slug: "new", name: "New", order: 1, color: "neutral", kind: "open", is_active: true, is_system: false },
    { id: "r2", version: 1, slug: "contacted", name: "Contacted", order: 2, color: "info", kind: "open", is_active: true, is_system: false },
    { id: "r3", version: 1, slug: "qualified", name: "Qualified", order: 3, color: "primary", kind: "open", is_active: true, is_system: false },
    { id: "r4", version: 1, slug: "converted", name: "Converted", order: 8, color: "success", kind: "won", is_active: true, is_system: true },
    { id: "r5", version: 1, slug: "lost", name: "Lost", order: 9, color: "danger", kind: "lost", is_active: true, is_system: true },
  ],
  lost_reasons: [
    { id: "r6", version: 1, slug: "price", name: "Price", order: 1, requires_description: false, is_active: true },
    { id: "r7", version: 1, slug: "other", name: "Other", order: 2, requires_description: true, is_active: true },
  ],
  sources: [
    { id: "r8", version: 1, slug: "referral", name: "Referral", order: 1, is_active: true },
    { id: "r9", version: 1, slug: "website", name: "Website", order: 2, is_active: true },
  ],
};

export const PROSPECT: Prospect = {
  id: "p1", name: "Sample Prospect 1", brand_name: "Sample Brand", subject: "Physics", stage: "new", source: "referral",
  assignee: "u1", assignee_name: "Op Erator", lost_reason: null, last_activity_at: "2026-12-08T10:00:00Z",
  next_follow_up: { id: "f1", kind: "call", title: "Call back about the demo", version: 2, due_on: "2026-12-07", due_time: null, status: "overdue" },
  priority: "high", never_contacted: false, phone_masked: MASKED, has_whatsapp: false,
  last_action: { id: "a2", kind: "call", outcome: "answered", by: "u1", by_name: "Op Erator", at: "2026-12-08T10:00:00Z", text: "Interested in a demo.", more: false },
  version: 3, created_at: "2026-12-01T08:00:00Z", updated_at: "2026-12-08T10:00:00Z",
};

export const DETAIL: ProspectDetail = {
  ...PROSPECT,
  notes: "Teaches two groups.",
  lost_description: "",
  estimate_minor: null,
  estimate_currency: null,
  package: null,
  lost_at: null,
  created_by: "u1",
  created_by_name: "Op Erator",
  converted_client: null,
  converted_client_name: null,
  converted_at: null,
  contacts: { phone: MASKED, whatsapp: null, email: "s•••@example.test" },
};

export const COUNTS = { stages: { new: 4, contacted: 2, qualified: 0, converted: 1, lost: 3 }, open: 6, mine: 2, no_next_step: 1, due_today: 1, overdue: 1, never_contacted: 3 };

export const ACTIVITIES: Activity[] = [
  {
    id: "a2", kind: "call", outcome: "answered", occurred_at: "2026-12-08T10:00:00Z", duration_minutes: 12,
    body: "Interested in a demo.", author: "u1", author_name: "Op Erator", from_stage: "", to_stage: "", assignee: null,
    assignee_name: null, previous_assignee: null, previous_assignee_name: null, created_at: "2026-12-08T10:00:00Z",
  },
  {
    id: "a1", kind: "stage_changed", outcome: "", occurred_at: "2026-12-02T10:00:00Z", duration_minutes: null, body: "",
    author: "u1", author_name: "Op Erator", from_stage: "new", to_stage: "contacted", assignee: null, assignee_name: null,
    previous_assignee: null, previous_assignee_name: null, created_at: "2026-12-02T10:00:00Z",
  },
];

export const NOTE: Activity = { ...ACTIVITIES[0]!, id: "n1", kind: "note", outcome: "", duration_minutes: null, body: "Prefers evenings." };

export const FOLLOW_UPS: FollowUp[] = [
  {
    id: "f1", prospect: "p1", prospect_name: "Sample Prospect 1", kind: "call", title: "Call back about the demo",
    due_on: "2026-12-07", due_time: "14:00:00", status: "overdue", assignee: "u1", assignee_name: "Op Erator", prospect_assignee: "u1",
    done_at: null, cancelled_at: null, version: 2,
  },
  {
    id: "f0", prospect: "p1", prospect_name: "Sample Prospect 1", kind: "whatsapp", title: "Send the price list",
    due_on: "2026-12-01", due_time: null, status: "done", assignee: "u1", assignee_name: "Op Erator", prospect_assignee: "u1",
    done_at: "2026-12-01T09:00:00Z", cancelled_at: null, version: 3,
  },
];

/** "My follow-ups" (PR C5): the pills' counts and the strip from 9 Dec 2026 (a Wednesday), today first. */
export const FOLLOW_UP_COUNTS: FollowUpCounts = {
  tabs: { overdue: 1, today: 2, upcoming: 4, done: 7 },
  days: ["2026-12-09", "2026-12-10", "2026-12-11", "2026-12-12", "2026-12-13", "2026-12-14", "2026-12-15"]
    .map((date, index) => ({ date, count: [2, 1, 0, 0, 3, 0, 0][index]!, today: index === 0 })),
};

export const NO_REMINDERS: FollowUpReminders = { attention: 0, to_remind: [] };

export const PEOPLE = { results: [{ id: "u1", name: "Op Erator" }, { id: "u2", name: "Sample Seller" }] };

/** A staff user with these CRM permissions, each at its scope. */
export function crmUser(permissions: Record<string, "all" | "own">): Me {
  return { id: "u1", email: "op@example.test", name: "Op Erator", permissions };
}

export const READER = crmUser({ "crm.view": "all" });
export const SALES = crmUser({ "crm.view": "own", "crm.manage": "own" });
export const LEAD = crmUser({ "crm.view": "all", "crm.manage": "all", "crm.assign": "all" });

const FEED_ROW = { duration_minutes: null, author: "u1", author_name: "Op Erator", from_stage: "", to_stage: "", prospect: { id: "p1", name: "Sample Prospect 1", brand_name: "Sample Brand", stage: "contacted" } };
export const FEED: Feed = {
  count: 3, next: null, previous: null, days: [{ day: "2026-12-08", count: 7 }, { day: "2026-12-07", count: 1 }],
  results: [
    { ...FEED_ROW, id: "e1", kind: "call", outcome: "interested", occurred_at: "2026-12-08T11:10:00Z", body: "Wants a demo.", from_stage: "new", to_stage: "contacted" },
    { ...FEED_ROW, id: "e2", kind: "note", outcome: "", occurred_at: "2026-12-08T09:00:00Z", body: "Prefers evenings.", author: "u2", author_name: "Sample Seller" },
    { ...FEED_ROW, id: "e3", kind: "whatsapp", outcome: "sent", occurred_at: "2026-12-07T09:00:00Z", body: "" },
  ],
};
const FIGURES = { calls_today: 14, answered_today: 9, whatsapp_today: 6, meetings_today: 1, calls_week: 62, leads_contacted_week: 23, followups_done_week: 18, followups_overdue: 3 };
export const SUMMARY: ActivitySummary = {
  today: "2026-12-08", week_from: "2026-12-05", totals: FIGURES,
  sellers: [{ ...FIGURES, id: "u1", name: "Op Erator", calls_today: 8, calls_week: 31, leads_contacted_week: 11, followups_done_week: 9, followups_overdue: 1 }, { ...FIGURES, id: "u2", name: "Sample Seller", calls_today: 0, calls_week: 2, leads_contacted_week: 2, followups_done_week: 0, followups_overdue: 0 }],
};

/** Two leads overdue, one due today at 5:30 PM, one never contacted; one of the five is done. */
export const SALES_TODAY: SalesToday = {
  date: "2026-12-08", done: 1, to_go: 4,
  groups: {
    overdue: { count: 2, results: [PROSPECT, { ...PROSPECT, id: "p2", name: "Sample Prospect 2", next_follow_up: { ...PROSPECT.next_follow_up!, id: "f2", title: "Send the price list", due_on: "2026-12-05" } }] },
    today: { count: 1, results: [{ ...PROSPECT, id: "p3", name: "Sample Prospect 3", has_whatsapp: true, next_follow_up: { ...PROSPECT.next_follow_up!, id: "f3", title: "Demo with his partner", due_on: "2026-12-08", due_time: "17:30:00", status: "due" } }] },
    never_contacted: { count: 1, results: [{ ...PROSPECT, id: "p4", name: "Sample Prospect 4", next_follow_up: null, last_action: null, never_contacted: true }] },
  },
  tomorrow: { count: 7, results: [{ id: "f9", prospect: "p9", prospect_name: "Sample Prospect 9", kind: "call", title: "First call", due_on: "2026-12-09", due_time: "10:00:00", status: "upcoming", assignee: "u1", assignee_name: "Op Erator", prospect_assignee: "u1", done_at: null, cancelled_at: null, version: 1 }] },
};

/** Every response the CRM screens ask for, for one prospect; `override` answers first. */
export function crmServer(override: (request: Request, url: URL) => Response | undefined | Promise<Response | undefined> = () => undefined) {
  return async (request: Request, url: URL) => {
    const answer = await override(request, url);
    if (answer) return answer;
    const get = request.method === "GET";
    if (get && url.pathname === "/api/crm/options/") return Response.json(OPTIONS);
    if (get && url.pathname === "/api/crm/assignees/") return Response.json(PEOPLE);
    if (get && url.pathname === "/api/crm/prospects/counts/") return Response.json(COUNTS);
    if (get && url.pathname === "/api/crm/prospects/") return Response.json({ count: 1, next: null, previous: null, results: [PROSPECT] });
    if (get && url.pathname === "/api/crm/today/") return Response.json(SALES_TODAY);
    if (get && url.pathname === "/api/crm/activity/") return Response.json(FEED);
    if (get && url.pathname === "/api/crm/activity/summary/") return Response.json(SUMMARY);
    if (get && url.pathname === "/api/crm/prospects/p1/") return Response.json(DETAIL);
    if (get && url.pathname === "/api/crm/prospects/p1/timeline/") {
      const rows = url.searchParams.get("kind") === "note" ? [NOTE] : ACTIVITIES;
      return Response.json({ count: rows.length, next: null, previous: null, results: rows });
    }
    if (get && url.pathname === "/api/crm/prospects/p1/follow-ups/") return Response.json({ results: FOLLOW_UPS });
    if (get && url.pathname === "/api/crm/follow-ups/reminders/") return Response.json(NO_REMINDERS);
    if (get && url.pathname === "/api/crm/follow-ups/counts/") return Response.json(FOLLOW_UP_COUNTS);
    if (get && url.pathname === "/api/crm/follow-ups/") {
      const rows = url.searchParams.get("tab") === "done" ? [FOLLOW_UPS[1]!] : [FOLLOW_UPS[0]!];
      return Response.json({ count: rows.length, next: null, previous: null, results: rows });
    }
    if (url.pathname === "/api/auth/logout/") return new Response(null, { status: 204 });
    return undefined;
  };
}
