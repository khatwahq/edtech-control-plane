import { useT, type MessageKey } from "@/i18n";
import { describeApiError } from "@/lib/api/errorMessages";
import type { ApiError } from "@/lib/api/errors";

/** The catalogue key for the auth codes the sign-in screens know; any other code keeps the server's own wording. */
const CODES: Record<string, MessageKey> = {
  csrf_failed: "auth.error.csrf",
  invalid_credentials: "auth.error.invalid",
  invalid_link: "auth.error.link",
  throttled: "auth.error.throttled",
  session_ended: "auth.error.sessionEnded",
  session_expired: "auth.error.sessionEnded",
  not_authenticated: "auth.error.sessionEnded",
};

/**
 * The message to show for a failed auth call, in the language in use. Throttling and network errors get their own words;
 * a code this does not know keeps the server's message (the panel's other screens do the same).
 */
export function useAuthError(): (error: unknown) => string | null {
  const { t } = useT();
  return (error) => {
    if (!error) return null;
    const { status, code } = error as Partial<ApiError>;
    if (status === 0) return t("auth.error.network");
    const key = code && Object.hasOwn(CODES, code) ? CODES[code] : undefined;
    return key ? t(key) : describeApiError(error);
  };
}
