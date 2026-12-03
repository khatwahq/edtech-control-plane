import type { ApiError } from "./errors";

const sessionEnded = "Your session has ended. Sign in again.";
const hostOnly = "Owners and the Owner role are managed only with the host commands.";
const messages: Record<string, string> = {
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
  session_ended: sessionEnded,
  session_expired: sessionEnded,
  not_authenticated: sessionEnded,
};

export function describeApiError(error: unknown): string {
  const apiError = error as Partial<ApiError> | null;
  if (apiError?.status === 0) return "Could not reach the server.";
  const code = apiError?.code;
  const mapped = code && Object.hasOwn(messages, code) ? messages[code] : undefined;
  return mapped ?? apiError?.message ?? "Something went wrong.";
}

export function fieldErrors(error: unknown): Record<string, string[]> {
  const fields = (error as Partial<ApiError> | null)?.fields;
  if (!fields || typeof fields !== "object") return {};
  return Object.fromEntries(Object.entries(fields).filter(([, values]) =>
    Array.isArray(values) && values.every((value) => typeof value === "string"),
  ));
}
