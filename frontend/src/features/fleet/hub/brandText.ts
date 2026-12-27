import { describeApiError } from "@/lib/api/errorMessages";
import type { ApiError } from "@/lib/api/errors";

/** The errors this tab can meet, in the board's words (Arabic through tx); an unknown code keeps the shared English text, or a plain Arabic line. */
const FAILURES: Record<string, string> = {
  stale_version: "Someone else changed this meanwhile. Reload the page to see their changes.",
  step_up_required: "Confirmation with your authenticator is required. Try again and enter a code.",
  permission_denied: "You don't have permission to do this.",
  throttled: "Too many requests. Wait a little and try again.",
  not_found: "It no longer exists. Reload the page.",
  unknown_field: "Some fields are not part of this form.",
  bad_values: "Send the values as text.",
};
export function failureText(error: ApiError, tx: (en: string) => string, language: string): string {
  const known = error.code ? FAILURES[error.code] : undefined;
  if (known) return tx(known);
  return language === "ar" ? tx("The colours could not be saved. Try again.") : describeApiError(error);
}
