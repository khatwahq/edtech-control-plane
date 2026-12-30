import { fetchBaseQuery, type BaseQueryFn, type FetchArgs } from "@reduxjs/toolkit/query/react";
import { toast } from "sonner";

import { CSRF_HEADER_NAME, isUnsafeMethod, readCsrfToken } from "./csrf";
import { toApiError, type ApiError } from "./errors";
import { notifyUnauthorized } from "./session";
import { requestStepUp } from "./stepUp";

export interface RequestOptions {
  /** The caller shows the error itself (for example a form showing field errors). */
  silent?: boolean;
  /** Auth endpoints (login, TOTP, links): a 401 there is an answer for the form, not a signed-out session. */
  noAuthRedirect?: boolean;
  /** Says whether the page that asks is still there: no code is asked for after it was left. Without it, a request asks wherever the person is. */
  whileOpen?: (url: string) => boolean;
}

/** Same origin only: an absolute URL built from the page's own origin, so no request can leave it. */
export const API_BASE_URL = new URL("/api/", window.location.origin).toString();

const rawBaseQuery = fetchBaseQuery({
  baseUrl: API_BASE_URL,
  credentials: "include",
  timeout: 30_000,
  prepareHeaders: (headers) => {
    headers.set("Accept", "application/json");
    return headers;
  },
});

/**
 * The one base query of the app (ARCHITECTURE.md §8):
 * - the session travels in an httpOnly cookie; nothing is stored in the browser and no Authorization header is sent;
 * - unsafe methods carry the CSRF token in X-CSRFToken;
 * - every error is turned into one shape, ApiError;
 * - 401 hands over to the registered unauthorized handler (login with a safe `next`);
 * - 403 `step_up_required` asks for a TOTP (StepUpDialog) and retries the request once;
 * - unexpected errors (network, 5xx) show one toast, unless the caller is silent.
 */
function withCsrf(args: string | FetchArgs): FetchArgs {
  const request: FetchArgs = typeof args === "string" ? { url: args } : { ...args };
  if (isUnsafeMethod(request.method)) {
    const token = readCsrfToken();
    const headers = new Headers(request.headers as HeadersInit | undefined);
    if (token) headers.set(CSRF_HEADER_NAME, token);
    request.headers = headers;
  }
  return request;
}

export const baseQuery: BaseQueryFn<string | FetchArgs, unknown, ApiError, RequestOptions> = async (
  args,
  api,
  extraOptions,
) => {
  let result = await rawBaseQuery(withCsrf(args), api, extraOptions ?? {});
  if (result.error) {
    const first = toApiError(result.error);
    if (first.status === 403 && first.code === "step_up_required" && first.purpose) {
      // One dialog, one retry: a second step_up_required is returned to the caller, never looped.
      const url = typeof args === "string" ? args : args.url;
      if (extraOptions?.whileOpen?.(url) !== false && await requestStepUp(first.purpose)) result = await rawBaseQuery(withCsrf(args), api, extraOptions ?? {});
    }
  }
  if (!result.error) return { data: result.data, meta: result.meta };

  const error = toApiError(result.error);
  if (error.status === 401 && !extraOptions?.noAuthRedirect) {
    notifyUnauthorized(error.code);
  } else if (!extraOptions?.silent && (error.status === 0 || error.status >= 500)) {
    toast.error(error.message, { id: `api-${error.code}` });
  }
  return { error, meta: result.meta };
};
