import { describeApiError } from "@/lib/api/errorMessages";
import type { ApiError } from "@/lib/api/errors";

/** The message to show for a failed auth call. Throttling and network errors get their own words. */
export function authErrorMessage(error: unknown): string | null {
  if (!error) return null;
  if ((error as Partial<ApiError>).code === "csrf_failed") return "The page expired. Reload it and try again.";
  return describeApiError(error);
}
