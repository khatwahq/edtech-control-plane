import { describeApiError } from "@/lib/api/errorMessages";
import type { ApiError } from "@/lib/api/errors";

/**
 * Every code the CRM's API refuses a request with (backend crm/services.py, crm/exceptions.py), in plain words. A test
 * (codes.test.ts) reads those files and fails when a code there has no sentence here. None of them repeats a value the
 * person typed: the duplicate check says only that one exists (docs/design/crm.md §9.2).
 */
export const CRM_REFUSAL_TEXT: Record<string, string> = {
  permission_denied: "You don't have the CRM permission for this lead.",
  assign_exceeds_actor: "You can't give someone access to this lead that you don't have yourself.",
  assignee_cannot_see: "This person can't be given this lead: they can't see it (they need the permission to view leads).",
  duplicate_contact: "A lead with this phone number or email address already exists. Ask someone who can see every lead to find it.",
  already_converted: "This lead is converted: its stage is final.",
  prospect_lost: "This lead is lost. Reopen it first.",
  prospect_erased: "This lead's personal data was erased, so it can't be converted.",
  not_lost: "Only a lost lead can be reopened.",
  no_open_stage: "The pipeline has no active open stage. Ask an Owner to set the pipeline up.",
  followup_closed: "This follow-up is already done or cancelled.",
  contact_not_set: "This lead has no such contact any more. Reload the page.",
  not_found: "This lead no longer exists, or it is no longer assigned to you. Reload the page.",
  stale_version: "Someone else changed this lead meanwhile, so nothing was saved. Reload to see their change, then try again.",
  version_required: "This page is out of date. Reload it and try again.",
  throttled: "Too many contact requests. Try again later.", // with the wait, when the API gives it: contactWaitText
};

/**
 * Every code the conversion (PR C6, backend crm/services.py `convert`, and fleet's `create_client` and `add_contact`
 * inside it) refuses with, in the words the Convert dialog shows; a test reads those files. They come before the CRM's
 * general words (crmErrorText): the conversion needs a client permission too, and a slug is fleet's.
 */
export const CONVERT_REFUSAL_TEXT: Record<string, string> = {
  permission_denied: "Converting needs both the permission to manage this lead and the permission to manage clients.",
  slug_taken: "Another client already has this slug. Nothing was created: choose another slug.",
  already_converted: "This lead is already converted, so nothing was created.",
  prospect_lost: "This lead is lost, so it can't be converted. Reopen it first.",
  prospect_erased: "This lead's personal data was erased, so it can't be converted.",
  archived: "The new client was archived meanwhile, so nothing was created. Reload the page.",
  not_found: "This lead no longer exists, or it is no longer assigned to you. Reload the page.",
  stale_version: "Someone else changed this lead meanwhile, so nothing was created. Check it and convert again.",
  version_required: "This page is out of date. Reload it and try again.",
};

export function convertErrorText(error: unknown): string {
  const code = (error as Partial<ApiError> | null)?.code;
  return code && Object.hasOwn(CONVERT_REFUSAL_TEXT, code) ? CONVERT_REFUSAL_TEXT[code]! : crmErrorText(error);
}

/**
 * Every code the Pipeline settings' API refuses a write with (backend crm/pipeline.py), in plain words; a test reads
 * that file too. The CRM's general words (crmErrorText) speak of a lead, so these come first on the settings screens.
 */
export const PIPELINE_REFUSAL_TEXT: Record<string, string> = {
  permission_denied: "You need the permission to configure the pipeline (pipeline.configure).",
  not_found: "It no longer exists. Reload the page.",
  invalid_name: "Give it a name (at most 60 characters for a stage, 80 for a lost reason or a source).",
  name_taken: "Another one in this list already has this name.",
  list_full: "This list is full (50). Deactivate one you no longer use instead of adding another.",
  system_stage: "Converted and Lost are system stages: they can be renamed and recoloured, never deactivated.",
  last_open_stage: "The pipeline needs at least one active open stage: activate another one first.",
  last_lost_reason: "At least one lost reason must stay active: activate another one first.",
  order_mismatch: "The list changed while you were moving it. It has been reloaded: move it again.",
  stale_version: "Someone else changed this meanwhile, so nothing was saved. It has been reloaded: check it and try again.",
  version_required: "This page is out of date. Reload it and try again.",
};

export function pipelineErrorText(error: unknown): string {
  const code = (error as Partial<ApiError> | null)?.code;
  return code && Object.hasOwn(PIPELINE_REFUSAL_TEXT, code) ? PIPELINE_REFUSAL_TEXT[code]! : describeApiError(error);
}

/** "minutes" after a number, as Arabic counts them. */
function arabicMinutes(n: number): string {
  if (n === 1) return "دقيقة";
  if (n === 2) return "دقيقتين";
  return `${n} ${n % 100 >= 3 && n % 100 <= 10 ? "دقايق" : "دقيقة"}`;
}

/** What a spent contact budget says: when to try again, in the screen's language (PreferencesProvider sets it on <html>). */
function contactWaitText(seconds: number | undefined): string {
  const arabic = document.documentElement.lang === "ar";
  if (!seconds) return arabic ? "طلبات كتير على بيانات التواصل. جرّب تاني بعد شوية." : CRM_REFUSAL_TEXT.throttled!;
  const n = Math.ceil(seconds / 60);
  return arabic ? `طلبات كتير على بيانات التواصل. جرّب تاني بعد ${arabicMinutes(n)}.` : `Too many contact requests. Try again in ${n} min.`;
}

/** The sentence for a refusal of a CRM request: the CRM's own words first, then the panel's usual ones. */
export function crmErrorText(error: unknown): string {
  if ((error as Partial<ApiError> | null)?.code === "throttled") return contactWaitText((error as Partial<ApiError>).retry_after);
  const code = (error as Partial<ApiError> | null)?.code;
  return code && Object.hasOwn(CRM_REFUSAL_TEXT, code) ? CRM_REFUSAL_TEXT[code]! : describeApiError(error);
}

export function isStale(error: unknown): boolean {
  return (error as Partial<ApiError> | null)?.code === "stale_version";
}

/** A refused write on a follow-up: the stale sentence names the follow-up, which has already been reloaded. */
export function followUpErrorText(error: unknown): string {
  return isStale(error) ? "Someone else changed this follow-up meanwhile. It has been reloaded: try again." : crmErrorText(error);
}

/**
 * Whether the write was refused because a colleague had already closed the follow-up. The server checks the version
 * first, so that usually answers as stale with the closed row in `current`.
 */
export function closedMeanwhile(error: unknown): boolean {
  const refusal = error as Partial<ApiError> | null;
  const current = refusal?.current as { done_at?: string | null; cancelled_at?: string | null } | undefined;
  return refusal?.code === "followup_closed" || (isStale(error) && !!(current?.done_at || current?.cancelled_at));
}

/** A follow-up's derived status (backend crm/models.py UPCOMING, DUE, OVERDUE, DONE, CANCELLED). */
export const FOLLOWUP_STATUS_TEXT: Record<string, string> = {
  upcoming: "Upcoming",
  due: "Due",
  overdue: "Overdue",
  done: "Done",
  cancelled: "Cancelled",
};

/** Every activity kind (backend crm/models.py ActivityKind): what people log, then what the services record. */
export const ACTIVITY_KIND_TEXT: Record<string, string> = {
  call: "Call",
  whatsapp: "WhatsApp",
  meeting: "Meeting",
  demo: "Demo",
  note: "Note",
  created: "Lead added",
  stage_changed: "Stage changed",
  assigned: "Assigned",
  lost: "Marked lost",
  reopened: "Reopened",
  converted: "Converted",
  erased: "Personal data erased",
  revealed: "Contact shown",
};

/** Every outcome of a logged activity (backend crm/models.py OUTCOMES). */
export const OUTCOME_TEXT: Record<string, string> = {
  answered: "Answered",
  no_answer: "No answer",
  busy: "Busy",
  wrong_number: "Wrong number",
  replied: "Replied",
  no_reply: "No reply",
  sent: "Sent",
  held: "Held",
  no_show: "No show",
  rescheduled: "Rescheduled",
  cancelled: "Cancelled · state",
  call_back_later: "Call back later",
  interested: "Interested",
  not_interested: "Not interested",
  // which contact was shown (kind "revealed")
  phone: "Phone",
  whatsapp: "WhatsApp",
  email: "Email",
};

/** A follow-up's kind (backend crm/models.py FollowUp.Kind). */
export const FOLLOWUP_KIND_TEXT: Record<string, string> = {
  call: "Call",
  whatsapp: "WhatsApp",
  meeting: "Meeting",
  demo: "Demo",
  other: "Other",
};

/** The kinds a person logs and their fixed outcomes (backend crm/models.py PEOPLE_KINDS and OUTCOMES). */
export const LOGGED_KINDS = ["call", "whatsapp", "meeting", "demo", "note"] as const;
export const OUTCOMES: Record<string, string[]> = {
  call: ["answered", "no_answer", "busy", "call_back_later", "interested", "not_interested", "wrong_number"],
  whatsapp: ["replied", "no_reply", "sent", "call_back_later", "interested", "not_interested"],
  meeting: ["held", "no_show", "rescheduled", "cancelled", "call_back_later", "interested", "not_interested"],
  demo: ["held", "no_show", "rescheduled", "cancelled", "call_back_later", "interested", "not_interested"],
};
export const TIMED_KINDS = ["call", "meeting", "demo"];

export const CONTACT_LABEL: Record<"phone" | "whatsapp" | "email", string> = {
  phone: "Phone",
  whatsapp: "WhatsApp",
  email: "Email",
};

export function textOf(map: Record<string, string>, code: string | null | undefined): string {
  return code && Object.hasOwn(map, code) ? map[code]! : code || "—";
}
