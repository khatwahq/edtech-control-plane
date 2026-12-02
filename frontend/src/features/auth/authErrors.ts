import type { ApiError } from "@/lib/api/errors";

/** The message to show for a failed auth call. Throttling and network errors get their own words. */
export function authErrorMessage(error: unknown): string | null {
  if (!error) return null;
  const apiError = error as Partial<ApiError>;
  if (apiError.code === "throttled") return "Too many attempts. Wait a minute and try again.";
  if (apiError.status === 0) return "Could not reach the server.";
  if (apiError.code === "csrf_failed") return "The page expired. Reload it and try again.";
  return apiError.message ?? "Something went wrong.";
}
