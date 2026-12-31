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
  /** Only on `429 throttled` from a cooldown (release polling) or a CRM contact budget: seconds until the next attempt is accepted. */
  retry_after?: number;
  /** Only on the CRM's `409 already_converted`, to a caller who may see clients: the client it became (PR C6). */
  client_id?: string;
  /** Only on finance's `409 duplicate_reference` / `possible_duplicate`: the ids of the earlier rows that match. */
  payments?: string[];
  /** Only on finance's `409 draft_exists` / `already_issued`: the invoice the month already has. */
  invoice?: string;
  /** Only when an invoice is refused for revenue share missing from its draft: every reason that must be confirmed. */
  missing_commission?: string[];
  /** Only on `409 order_credit_open`: what the client's next invoice still gives back for reversed orders, in minor units. */
  open_minor?: number;
  /** Only on a site-settings 409 (contact_unsupported, not_offered, deployment_in_progress, settings_job_running): the server it is about. */
  server?: string;
  /**
   * Only on a deploy request's `409 features_file_not_confirmed` (GAP 11b): whether an Owner may ship the client's
   * signed features file with the first deploy of this fresh server, and, when true, what the dialog shows.
   */
  first_gated_available?: boolean;
  first_gated?: FirstGatedOffer;
}

/** What the "First deploy with features file" dialog shows (backend deployments.prechecks.first_gated_offer). */
export interface FirstGatedOffer {
  file: string;
  version: number;
  sha256_prefix: string;
  modules: string[];
  expires_at: string;
  server: string;
  server_label: string;
  release: string;
  tag: string;
}

function isOffer(value: unknown): value is FirstGatedOffer {
  if (typeof value !== "object" || value === null) return false;
  const offer = value as Record<string, unknown>;
  return (
    ["file", "sha256_prefix", "expires_at", "server", "server_label", "release", "tag"].every((key) => typeof offer[key] === "string") &&
    typeof offer.version === "number" &&
    Array.isArray(offer.modules) && offer.modules.every((key) => typeof key === "string")
  );
}

function isApiErrorBody(value: unknown): value is ApiError {
  if (typeof value !== "object" || value === null) return false;
  const body = value as Record<string, unknown>;
  return typeof body.code === "string" && typeof body.message === "string";
}

export function toApiError(error: FetchBaseQueryError): ApiError {
  if (typeof error.status === "number") {
    if (isApiErrorBody(error.data)) {
      const {
        code, message, fields, purpose, version, current, retry_after: retryAfter, client_id: clientId, payments,
        invoice, missing_commission: missingCommission, open_minor: openMinor, server,
        first_gated_available: firstGatedAvailable, first_gated: firstGated,
      } = error.data;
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
        ...(typeof invoice === "string" && invoice ? { invoice } : {}),
        ...(Array.isArray(missingCommission) && missingCommission.every((code) => typeof code === "string") ? { missing_commission: missingCommission } : {}),
        ...(typeof openMinor === "number" && Number.isSafeInteger(openMinor) ? { open_minor: openMinor } : {}),
        ...(typeof server === "string" && server ? { server } : {}),
        ...(typeof firstGatedAvailable === "boolean" ? { first_gated_available: firstGatedAvailable && isOffer(firstGated) } : {}),
        ...(firstGatedAvailable === true && isOffer(firstGated) ? { first_gated: firstGated } : {}),
      };
    }
    // the panel's own sentence, in the screen's language (PreferencesProvider sets it on <html>)
    const message = document.documentElement.lang === "ar" ? "رد السيرفر مش مفهوم." : "The server returned an unexpected response.";
    return { status: error.status, code: "http_error", message, fields: {} };
  }
  // FETCH_ERROR, PARSING_ERROR, TIMEOUT_ERROR, CUSTOM_ERROR: no HTTP status
  const message =
    error.status === "TIMEOUT_ERROR" ? "The server took too long to answer." : "Could not reach the server.";
  return { status: 0, code: error.status.toLowerCase(), message, fields: {} };
}
