import type { FetchBaseQueryError } from "@reduxjs/toolkit/query";

/** The API's one error shape (ARCHITECTURE.md §8), produced by core.exceptions on the backend. */
export interface ApiError {
  status: number;
  code: string;
  message: string;
  fields: Record<string, string[]>;
  /** Only on `403 step_up_required`: what the step-up proof must be for. */
  purpose?: string;
  /** Only on `409 stale_version`: the current version and the current state of what the write would have replaced. */
  version?: number;
  current?: unknown;
  /** Only on `429 throttled` from a cooldown (release polling): seconds until the next attempt is accepted. */
  retry_after?: number;
  /** Only on the CRM's `409 already_converted`, to a caller who may see clients: the client it became (PR C6). */
  client_id?: string;
  /** Only on finance's `409 duplicate_reference` / `possible_duplicate`: the ids of the earlier rows that match. */
  payments?: string[];
}

function isApiErrorBody(value: unknown): value is ApiError {
  if (typeof value !== "object" || value === null) return false;
  const body = value as Record<string, unknown>;
  return typeof body.code === "string" && typeof body.message === "string";
}

export function toApiError(error: FetchBaseQueryError): ApiError {
  if (typeof error.status === "number") {
    if (isApiErrorBody(error.data)) {
      const { code, message, fields, purpose, version, current, retry_after: retryAfter, client_id: clientId, payments } = error.data;
      return {
        status: error.status,
        code,
        message,
        fields: fields ?? {},
        ...(typeof purpose === "string" ? { purpose } : {}),
        ...(typeof version === "number" && typeof current === "object" && current !== null ? { version, current } : {}),
        ...(typeof retryAfter === "number" && Number.isFinite(retryAfter) && retryAfter > 0 ? { retry_after: retryAfter } : {}),
        ...(typeof clientId === "string" && clientId ? { client_id: clientId } : {}),
        ...(Array.isArray(payments) && payments.every((id) => typeof id === "string") ? { payments } : {}),
      };
    }
    return { status: error.status, code: "http_error", message: "The server returned an unexpected response.", fields: {} };
  }
  // FETCH_ERROR, PARSING_ERROR, TIMEOUT_ERROR, CUSTOM_ERROR: no HTTP status
  const message =
    error.status === "TIMEOUT_ERROR" ? "The server took too long to answer." : "Could not reach the server.";
  return { status: 0, code: error.status.toLowerCase(), message, fields: {} };
}
