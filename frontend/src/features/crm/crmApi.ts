import { api } from "@/lib/api/api";
import type { ApiError } from "@/lib/api/errors";
import type { Page } from "@/features/fleet/fleetApi";

/**
 * The sales CRM's API (docs/design/crm.md, PRs C1–C4). No answer here carries a prospect's contact in clear except
 * the reveal's, and that one is never kept in the cache: the caller reads it and resets the request at once (§2.6).
 * A phone number or email address is only ever sent in a POST body (the lookup, a create or an edit), never in a URL.
 */

export type StageKind = "open" | "won" | "lost";
export type StageColor = "neutral" | "info" | "primary" | "warning" | "success" | "danger";
export type FollowUpStatus = "upcoming" | "due" | "overdue" | "done" | "cancelled";
export type ContactField = "phone" | "whatsapp" | "email";

/** A row of the pipeline's lists (PR C7 edits them by id, naming its version; the slug is the server's, fixed). */
interface PipelineRow {
  id: string;
  version: number;
}

export interface Stage extends PipelineRow {
  slug: string;
  name: string;
  order: number;
  color: StageColor;
  kind: StageKind;
  is_active: boolean;
  is_system: boolean;
}

export interface LostReason extends PipelineRow {
  slug: string;
  name: string;
  order: number;
  requires_description: boolean;
  is_active: boolean;
}

export interface Source extends PipelineRow {
  slug: string;
  name: string;
  order: number;
  is_active: boolean;
}

/** The pipeline's three lists, as the settings' URLs name them (backend crm/views.py PIPELINE_LISTS). */
export type PipelineList = "stages" | "lost-reasons" | "sources";

/** What an edit may change: a name, a stage's colour, a lost reason's "needs a description", the active flag. */
export interface PipelineChanges {
  name?: string;
  color?: StageColor;
  requires_description?: boolean;
  is_active?: boolean;
}

export interface CrmOptions {
  stages: Stage[];
  lost_reasons: LostReason[];
  sources: Source[];
}

export type Priority = "high" | "medium" | "low";

/** What a person last did on a lead: the first line of what was written, with any contact in it hidden by the server. */
export interface LastAction {
  id: string;
  kind: string;
  outcome: string;
  by: string;
  by_name: string;
  at: string;
  text: string;
  more: boolean;
}

/** What the lists, the board and the sheet all say about a prospect. No contact in clear. */
export interface ProspectBase {
  id: string;
  name: string;
  brand_name: string;
  subject: string;
  stage: string;
  source: string | null;
  assignee: string | null;
  assignee_name: string | null;
  lost_reason: string | null;
  last_activity_at: string | null;
  /** The earliest open follow-up's day, time and status. Null: "No next step". */
  next_follow_up: { due_on: string; due_time: string | null; status: FollowUpStatus } | null;
  priority: Priority;
  version: number;
  created_at: string;
  updated_at: string;
}

/** A row of the leads list (docs/design/crm.md §12): also what was done last, the next step's words and the MASKED phone. */
export interface Prospect extends ProspectBase {
  next_follow_up: { id: string; kind: string; title: string; version: number; due_on: string; due_time: string | null; status: FollowUpStatus } | null;
  last_action: LastAction | null;
  never_contacted: boolean;
  phone_masked: string | null;
  has_whatsapp: boolean;
}

/** The sheet: each contact MASKED ("+20 10• ••• ••34"), or null when not set. "Show" is its own audited request. */
export interface ProspectDetail extends ProspectBase {
  notes: string;
  lost_description: string;
  lost_at: string | null;
  created_by: string;
  created_by_name: string;
  /** The client it was converted into (PR C6): its id and name only for a reader who may see clients, else null. */
  converted_client: string | null;
  converted_client_name: string | null;
  converted_at: string | null;
  contacts: Record<ContactField, string | null>;
  /** What the deal may be worth, and the package the lead is interested in; null when no one said. */
  estimate_minor: number | null;
  estimate_currency: string | null;
  package: { id: string; name: string; archived: boolean } | null;
}

export interface Activity {
  id: string;
  kind: string;
  outcome: string;
  occurred_at: string;
  duration_minutes: number | null;
  body: string;
  author: string | null;
  author_name: string | null;
  from_stage: string;
  to_stage: string;
  assignee: string | null;
  assignee_name: string | null;
  previous_assignee: string | null;
  previous_assignee_name: string | null;
  created_at: string;
}

/** One row of the feed of all leads: what a person did, and to whom. `body` has the contacts typed into it hidden. */
export interface FeedRow extends Pick<Activity, "id" | "kind" | "outcome" | "occurred_at" | "duration_minutes" | "body" | "author" | "author_name" | "from_stage" | "to_stage"> {
  prospect: { id: string; name: string; brand_name: string; stage: string };
}
/** `days`: each day of the page with its count over the whole filtered list. */
export interface Feed extends Page<FeedRow> { days: { day: string; count: number }[] }
export interface FeedFilters { seller?: string; kind?: string; outcome?: string; stage?: string; period?: string; from?: string; to?: string; page?: number }

/** What the sellers did today, and since Saturday ("week"). */
export interface SalesFigures {
  calls_today: number; answered_today: number; whatsapp_today: number; meetings_today: number;
  calls_week: number; leads_contacted_week: number; followups_done_week: number; followups_overdue: number;
}
export interface ActivitySummary { today: string; week_from: string; totals: SalesFigures; sellers: (SalesFigures & { id: string; name: string })[] }

export interface FollowUp {
  id: string;
  prospect: string;
  prospect_name: string;
  kind: string;
  title: string;
  due_on: string;
  due_time: string | null;
  status: FollowUpStatus;
  assignee: string;
  assignee_name: string;
  /** Whose lead it is: who may work the follow-up at scope "own". */
  prospect_assignee: string | null;
  done_at: string | null;
  cancelled_at: string | null;
  version: number;
}

/** The leads to work on now, each once. `next_follow_up` of a row is the follow-up that put it there. */
export type SalesGroup = "overdue" | "today" | "never_contacted";
export interface SalesToday {
  date: string;
  done: number;
  to_go: number;
  groups: Record<SalesGroup, { count: number; results: Prospect[] }>;
  tomorrow: { count: number; results: FollowUp[] };
}

export interface Counts {
  stages: Record<string, number>;
  open: number;
  mine: number;
  no_next_step: number;
  due_today: number;
  overdue: number;
  never_contacted: number;
}

export interface Assignee {
  id: string;
  name: string;
}

/** The list's filters as the URL keeps them (never a contact: those go through the POST lookup). */
export type ProspectFilters = Partial<Record<
  | "search" | "stage" | "assignee" | "include_closed" | "source" | "subject" | "next" | "lost_reason" | "sort" | "never_contacted" | "priority"
  | "created_from" | "created_to" | "activity_from" | "activity_to"
  // the counts only: "true" for the board's column headers, where the next follow-up status applies too (PR C4)
  | "board",
  string
>> & { page?: number };

export interface ProspectInput {
  name?: string;
  brand_name?: string;
  subject?: string;
  source?: string | null;
  notes?: string;
  priority?: Priority;
  phone?: string;
  whatsapp?: string;
  email?: string;
}

export interface FollowUpInput {
  kind: string;
  title: string;
  due_on: string;
  due_time?: string | null;
}

/** The conversion (PR C6, §3): the new client's slug (typed: it is also the confirmation) and name. */
export interface ConvertInput {
  id: string;
  version: number;
  slug: string;
  name: string;
  copy_contact: boolean;
}

export interface ConvertResult {
  prospect: ProspectDetail;
  /** The new client's id. */
  client: string;
}

export interface ActivityInput {
  kind: string;
  outcome?: string;
  occurred_at?: string;
  duration_minutes?: number | null;
  body?: string;
  stage?: string;
  version?: number;
  completes?: { id: string; version: number };
  next_follow_up?: FollowUpInput;
  /** Marks the lead lost in the same request (with `version`), in place of a stage and a next step. */
  lost?: { reason: string; description: string };
}

function query(path: string, filters: Record<string, string | number | undefined>) {
  const params = new URLSearchParams();
  for (const [key, raw] of Object.entries(filters)) {
    const value = raw === undefined ? "" : String(raw);
    if (!value || (key === "page" && value === "1")) continue;
    params.set(key, value);
  }
  const search = params.toString();
  return search ? `${path}?${search}` : path;
}

const id = (value: string) => encodeURIComponent(value);
const prospectPath = (prospectId: string) => `crm/prospects/${id(prospectId)}/`;

// Dialogs show their own errors; a write refreshes what it changed only once the server accepted it.
const write = {
  extraOptions: { silent: true },
  invalidatesTags: (_result: unknown, error: ApiError | undefined) => (error ? [] : ["Prospects" as const]),
};

// A follow-up write also reloads when someone else was there first (a newer version, or already closed): the row then
// shows as it is now, and the next try carries its new version.
const followUpWrite = {
  extraOptions: { silent: true },
  invalidatesTags: (_result: unknown, error: ApiError | undefined) =>
    !error || error.code === "stale_version" || error.code === "followup_closed" ? ["Prospects" as const] : [],
};

// A pipeline write reloads the lists once the server accepted it, or when it refused a stale version (someone changed
// the list meanwhile): every screen then shows the pipeline as it is now (a prospect names its stage by slug, so it
// shows a renamed stage's new name and colour with no prospect reloaded).
const pipelineWrite = {
  extraOptions: { silent: true },
  invalidatesTags: (_result: unknown, error: ApiError | undefined) =>
    !error || error.code === "stale_version" ? ["Pipeline" as const] : [],
};

export const crmApi = api.injectEndpoints({
  endpoints: (build) => ({
    // every screen's stages, lost reasons and sources: refetched when the Pipeline settings change one (PR C7)
    getCrmOptions: build.query<CrmOptions, void>({ query: () => "crm/options/", providesTags: ["Pipeline"] }),
    getAssignees: build.query<{ results: Assignee[] }, void>({ query: () => "crm/assignees/", providesTags: ["Prospects"] }),
    getProspects: build.query<Page<Prospect>, ProspectFilters>({
      query: (filters) => query("crm/prospects/", filters),
      providesTags: ["Prospects"],
    }),
    getProspectCounts: build.query<Counts, ProspectFilters>({
      query: (filters) => query("crm/prospects/counts/", filters),
      providesTags: ["Prospects"],
    }),
    getProspect: build.query<ProspectDetail, string>({ query: prospectPath, providesTags: ["Prospects"] }),
    getTimeline: build.query<Page<Activity>, { prospectId: string; kind?: string; page?: number }>({
      query: ({ prospectId, kind, page }) => query(`${prospectPath(prospectId)}timeline/`, { kind, page }),
      providesTags: ["Prospects"],
    }),
    getSalesToday: build.query<SalesToday, { assignee?: string }>({ query: (filters) => query("crm/today/", filters), providesTags: ["Prospects"] }),
    getActivityFeed: build.query<Feed, FeedFilters>({ query: (filters) => query("crm/activity/", { ...filters }), providesTags: ["Prospects"] }),
    getActivitySummary: build.query<ActivitySummary, void>({ query: () => "crm/activity/summary/", providesTags: ["Prospects"] }),
    getProspectFollowUps: build.query<{ results: FollowUp[] }, string>({
      query: (prospectId) => `${prospectPath(prospectId)}follow-ups/`,
      providesTags: ["Prospects"],
    }),
    /** The phone or email travels in the body, never in the URL (decision 20). Throttled with the reveal. */
    lookupProspects: build.mutation<{ results: Prospect[] }, { phone: string } | { email: string }>({
      query: (body) => ({ url: "crm/prospects/lookup/", method: "POST", body }),
      extraOptions: { silent: true },
    }),
    /** One contact in clear, audited and throttled. The caller keeps it in component state only and resets this. */
    revealContact: build.mutation<{ field: ContactField; value: string }, { prospectId: string; field: ContactField }>({
      query: ({ prospectId, field }) => ({ url: `${prospectPath(prospectId)}reveal/`, method: "POST", body: { field } }),
      extraOptions: { silent: true },
    }),
    createProspect: build.mutation<Prospect, ProspectInput & { name: string; assignee?: string | null }>({
      query: (body) => ({ url: "crm/prospects/", method: "POST", body }),
      ...write,
    }),
    updateProspect: build.mutation<ProspectDetail, ProspectInput & { id: string; version: number }>({
      query: ({ id: prospectId, ...body }) => ({ url: prospectPath(prospectId), method: "PATCH", body }),
      ...write,
    }),
    /** The board's move between open stages (PR C4), version checked: a 409 leaves the prospect where it was. */
    changeStage: build.mutation<ProspectDetail | null, { id: string; version: number; stage: string }>({
      query: ({ id: prospectId, ...body }) => ({ url: `${prospectPath(prospectId)}stage/`, method: "POST", body }),
      ...write,
    }),
    markLost: build.mutation<ProspectDetail, { id: string; version: number; reason: string; description?: string }>({
      query: ({ id: prospectId, ...body }) => ({ url: `${prospectPath(prospectId)}lost/`, method: "POST", body }),
      ...write,
    }),
    reopenProspect: build.mutation<ProspectDetail, { id: string; version: number }>({
      query: ({ id: prospectId, ...body }) => ({ url: `${prospectPath(prospectId)}reopen/`, method: "POST", body }),
      ...write,
    }),
    assignProspect: build.mutation<ProspectDetail | null, { id: string; version: number; assignee: string | null }>({
      query: ({ id: prospectId, ...body }) => ({ url: `${prospectPath(prospectId)}assign/`, method: "POST", body }),
      ...write,
    }),
    bulkAssign: build.mutation<{ assigned: number }, { assignee: string | null; items: { id: string; version: number }[] }>({
      query: (body) => ({ url: "crm/prospects/assign/", method: "POST", body }),
      ...write,
    }),
    /** Up to 50 leads to an open stage, all or nothing. */
    bulkMove: build.mutation<{ moved: number }, { stage: string; items: { id: string; version: number }[] }>({
      query: (body) => ({ url: "crm/prospects/move/", method: "POST", body }),
      ...write,
    }),
    logActivity: build.mutation<unknown, ActivityInput & { prospectId: string }>({
      query: ({ prospectId, ...body }) => ({ url: `${prospectPath(prospectId)}activities/`, method: "POST", body }),
      ...write,
    }),
    completeFollowUp: build.mutation<FollowUp, { id: string; version: number }>({
      query: ({ id: followUpId, version }) => ({ url: `crm/follow-ups/${id(followUpId)}/complete/`, method: "POST", body: { version } }),
      ...followUpWrite,
    }),
    cancelFollowUp: build.mutation<FollowUp, { id: string; version: number }>({
      query: ({ id: followUpId, version }) => ({ url: `crm/follow-ups/${id(followUpId)}/cancel/`, method: "POST", body: { version } }),
      ...followUpWrite,
    }),
    rescheduleFollowUp: build.mutation<FollowUp, { id: string; version: number; due_on: string; due_time: string | null }>({
      query: ({ id: followUpId, ...body }) => ({ url: `crm/follow-ups/${id(followUpId)}/reschedule/`, method: "POST", body }),
      ...followUpWrite,
    }),
    /** Converts an open prospect into a new client (PR C6): once; no undo. It also adds a client (and its contact). */
    convertProspect: build.mutation<ConvertResult, ConvertInput>({
      query: ({ id: prospectId, ...body }) => ({ url: `${prospectPath(prospectId)}convert/`, method: "POST", body }),
      extraOptions: { silent: true },
      invalidatesTags: (_result, error) => (error ? (error.code === "stale_version" || error.code === "already_converted" ? ["Prospects"] : []) : ["Prospects", "Clients"]),
    }),
    /** "Sales history" on a client's page (PR C6): the prospect it was converted from, if the reader may see it. */
    getProspectByClient: build.query<ProspectDetail, string>({
      query: (clientId) => `crm/prospects/by-client/${id(clientId)}/`,
      providesTags: ["Prospects"],
      extraOptions: { silent: true },
    }),
    /** The Pipeline settings (PR C7, pipeline.configure): add a row; the server makes its slug. */
    addPipelineRow: build.mutation<Stage | LostReason | Source, { list: PipelineList } & PipelineChanges & { name: string }>({
      query: ({ list, ...body }) => ({ url: `crm/pipeline/${list}/`, method: "POST", body }),
      ...pipelineWrite,
    }),
    /** Rename, recolour, (de)activate: on the version shown; a 409 sends the row as it is now and reloads the lists. */
    editPipelineRow: build.mutation<Stage | LostReason | Source, { list: PipelineList; id: string; version: number } & PipelineChanges>({
      query: ({ list, id: rowId, ...body }) => ({ url: `crm/pipeline/${list}/${id(rowId)}/`, method: "PATCH", body }),
      ...pipelineWrite,
    }),
    /** The full new order of a list (every open stage, or every row), each with its version, in one request. */
    reorderPipeline: build.mutation<{ results: (Stage | LostReason | Source)[] }, { list: PipelineList; items: { id: string; version: number }[] }>({
      query: ({ list, items }) => ({ url: `crm/pipeline/${list}/order/`, method: "POST", body: { items } }),
      ...pipelineWrite,
    }),
  }),
});

export const {
  useAddPipelineRowMutation, useEditPipelineRowMutation, useReorderPipelineMutation,
  useGetCrmOptionsQuery, useGetAssigneesQuery, useGetProspectsQuery, useGetProspectCountsQuery, useGetProspectQuery,
  useGetTimelineQuery, useGetSalesTodayQuery, useGetActivityFeedQuery, useGetActivitySummaryQuery, useGetProspectFollowUpsQuery, useLookupProspectsMutation, useRevealContactMutation,
  useCreateProspectMutation, useUpdateProspectMutation, useChangeStageMutation, useMarkLostMutation, useReopenProspectMutation,
  useAssignProspectMutation, useBulkAssignMutation,
  useBulkMoveMutation, useLogActivityMutation,
  useCompleteFollowUpMutation, useCancelFollowUpMutation, useRescheduleFollowUpMutation,
  useConvertProspectMutation, useGetProspectByClientQuery,
} = crmApi;
