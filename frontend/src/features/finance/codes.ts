import { describeApiError } from "@/lib/api/errorMessages";
import type { ApiError } from "@/lib/api/errors";

/**
 * Every code a conflict resolution is refused with (backend finance/conflicts.py, finance/exceptions.py), in plain
 * words. A test (codes.test.ts) reads those files and fails when a code there has no sentence here.
 */
export const CONFLICT_REFUSAL_TEXT: Record<string, string> = {
  permission_denied: "You need both finance permissions, finance.view and finance.manage, to resolve a conflict.",
  not_found: "This report does not exist any more. Go back to the alerts.",
  version_required: "This page is out of date. Reload it and try again.",
  stale_version:
    "Someone else resolved this conflict, or another conflicting report came in, while you were deciding. Nothing was changed. The page shows it as it is now: look again before you choose.",
  conflict_closed: "This conflict is already resolved. Nothing was changed.",
  unknown_choice: "That report is not one of this conflict's open choices any more. Reload the page.",
  conflict_outdated:
    "A newer version of this month's report has already settled the numbers, so another report of this version cannot be used. Keep the first report: that closes the conflict.",
  candidate_key_revoked: "The key that signed this report has been revoked since, so it cannot be used.",
};

export function conflictErrorText(error: unknown): string {
  const code = (error as Partial<ApiError> | null)?.code;
  return code && Object.hasOwn(CONFLICT_REFUSAL_TEXT, code) ? CONFLICT_REFUSAL_TEXT[code]! : describeApiError(error);
}

export function errorCode(error: unknown): string | undefined {
  return (error as Partial<ApiError> | null)?.code;
}
