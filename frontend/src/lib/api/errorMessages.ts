import { REFUSALS_AR, UNKNOWN_AR, UNREACHABLE_AR } from "@/i18n/refusalsAr";

import type { ApiError } from "./errors";

const sessionEnded = "Your session has ended. Sign in again.";
const hostOnly = "Owners and the Owner role are managed only with the host commands.";
export const messages: Record<string, string> = {
  escalation: "You can't grant a permission you don't hold at that scope.",
  own_role: "You can't change a role you hold or your own roles.",
  own_account: "You can't do this to your own account.",
  owner_role_locked: hostOnly,
  owner_host_only: hostOnly,
  owner_only: "Only an Owner can do this.",
  not_a_subset: "This user holds permissions you don't, so you can't manage them.",
  actor_inactive: "Your account is no longer active.",
  user_inactive: "This user is deactivated. Re-invite them instead.",
  not_invited: "This user has no open invitation.",
  not_activated: "This user hasn't activated their account yet. Cancel the invitation instead.",
  user_active: "This user is not deactivated.",
  email_taken: "A staff user with this email already exists.",
  name_taken: "A role with this name already exists.",
  role_changed: "A role was changed meanwhile. Reload and try again.",
  stale_version: "Someone else changed this meanwhile. It has been reloaded with your changes kept: review them and save again.",
  version_required: "This page is out of date. Reload it and try again.",
  remove_then_add: "To widen a dangerous permission, remove it, save, then add it again (it waits 24 hours).",
  permission_denied: "You don't have permission to do this.",
  throttled: "Too many requests. Wait a little and try again.",
  step_up_required: "Confirmation with your authenticator is required. Try again and enter a code.",
  not_found: "It no longer exists. Reload the page.",
  slug_taken: "A client with this slug already exists.",
  label_taken: "A server with this label already exists.",
  domain_taken: "Another client already has this domain.",
  not_ready: "Only a ready server can go into maintenance.",
  not_in_maintenance: "The server is not in maintenance.",
  in_maintenance: "The server is in maintenance. End maintenance first.",
  use_suspend_action: "The status changes only with Suspend or Un-suspend, which sign a features file.",
  maintenance_action_required: "Maintenance starts and ends only through its own actions, not through Edit.",
  owner_required: "Maintenance ended less than an hour ago: only an Owner can start it again now.",
  token_owner_required: "Until tokens are delivered over SSH, only an Owner can issue or rotate a report token.",
  token_exists: "The server already has a report token. Rotate or revoke it instead.",
  no_token: "The server has no live report token.",
  rotation_pending: "A rotation is already waiting for the new token's first report.",
  not_in_service: "Only a provisioned, ready or maintenance server can have a report token.",
  out_of_bounds: "That value is outside the rule's allowed range.",
  warning_after_critical: "The warning level must come before the critical level.",
  rule_fixed: "This rule cannot be changed.",
  unknown_rule: "There is no such rule.",
  no_override: "This server has no limit of its own for that rule.",
  archived: "It is archived. Restore it first.",
  client_archived: "A server can be assigned only to a client that is not archived.",
  client_not_found: "That client does not exist or you can't see it.",
  client_live: "This client is live: suspend or archive the client before taking its server away, decommissioning or archiving it.",
  decommissioned: "A decommissioned server cannot be assigned.",
  host_key_permission_required: "A server's address and host key change only through “Set address and host key”, which needs servers.set_host_key.",
  no_host_hold: "No change of this server's address or host key is on hold any more. Reload to see the current values.",
  already_archived: "It is already archived.",
  not_archived: "It is not archived.",
  release_withdrawn: "This release is withdrawn, so it cannot be pinned. Choose another release.",
  release_integrity_alert: "This release's tag moved to a different commit after it was first recorded, so it cannot be pinned.",
  release_not_found: "That release does not exist, or you cannot see releases.",
  already_withdrawn: "This release is already withdrawn.",
  not_withdrawn: "This release is not withdrawn.",
  session_ended: sessionEnded,
  signed_out_elsewhere: "You signed out in another tab. Sign in again.",
  session_expired: sessionEnded,
  not_authenticated: sessionEnded,
  currency_not_listed: "Choose a currency from the list in Settings, Lists.", // backend core/currencies.py
  currency_of_totals: "Every total is in EGP: it stays on the list, with its code.",
};

/** The sentence for a refusal, in the screen's language (PreferencesProvider sets it on <html>). A code the panel has no
 * words for keeps the server's own message, which is English. */
export function describeApiError(error: unknown): string {
  const apiError = error as Partial<ApiError> | null;
  const arabic = document.documentElement.lang === "ar";
  if (apiError?.status === 0) return arabic ? UNREACHABLE_AR : "Could not reach the server.";
  const code = apiError?.code;
  const words = arabic ? REFUSALS_AR : messages;
  const mapped = code && Object.hasOwn(words, code) ? words[code] : undefined;
  return mapped ?? apiError?.message ?? (arabic ? UNKNOWN_AR : "Something went wrong.");
}

export function fieldErrors(error: unknown): Record<string, string[]> {
  const fields = (error as Partial<ApiError> | null)?.fields;
  if (!fields || typeof fields !== "object") return {};
  const read = Object.entries(fields).filter(([, values]) => Array.isArray(values) && values.every((value) => typeof value === "string"));
  // the panel's own words: they name the tab as the menu does, whatever the server calls it
  const unlisted = (error as Partial<ApiError>).code === "currency_not_listed";
  return Object.fromEntries(unlisted ? read.map(([name]) => [name, [messages.currency_not_listed!]]) : read);
}
