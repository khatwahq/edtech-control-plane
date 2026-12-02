import type { FetchBaseQueryError } from "@reduxjs/toolkit/query";

/** The API's one error shape (ARCHITECTURE.md §8), produced by core.exceptions on the backend. */
export interface ApiError {
  status: number;
  code: string;
  message: string;
  fields: Record<string, string[]>;
}

function isApiErrorBody(value: unknown): value is ApiError {
  if (typeof value !== "object" || value === null) return false;
  const body = value as Record<string, unknown>;
  return typeof body.code === "string" && typeof body.message === "string";
}

export function toApiError(error: FetchBaseQueryError): ApiError {
  if (typeof error.status === "number") {
    if (isApiErrorBody(error.data)) {
      return { status: error.status, code: error.data.code, message: error.data.message, fields: error.data.fields ?? {} };
    }
    return { status: error.status, code: "http_error", message: "The server returned an unexpected response.", fields: {} };
  }
  // FETCH_ERROR, PARSING_ERROR, TIMEOUT_ERROR, CUSTOM_ERROR: no HTTP status
  const message =
    error.status === "TIMEOUT_ERROR" ? "The server took too long to answer." : "Could not reach the server.";
  return { status: 0, code: error.status.toLowerCase(), message, fields: {} };
}
