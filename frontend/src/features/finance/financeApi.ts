import { api } from "@/lib/api/api";
import type { ApiError } from "@/lib/api/errors";

/**
 * Conflicting monthly reports (FQ12, decision 44; backend finance/conflicts.py). Read with `finance.view`; the totals
 * are a client's sales and come only with `clients.business_metrics` too (`totals_visible`). Resolving needs
 * `finance.manage` and a fresh step-up (`finance.report_resolve`), which the base query asks for on its 403.
 */

/** One total of a report: integers of minor units per currency and method, never a float. */
export interface ReportTotal {
  currency: string;
  method: string;
  paid_count: number;
  paid_minor: number;
  exponent: number;
}

export interface ConflictSide {
  id: string;
  state: string;
  server: string;
  received_at: string;
  signed_by: string;
  payload_sha256: string;
  totals?: ReportTotal[];
}

export interface Conflict {
  /** The id of the report kept for the version: the screen's id. */
  id: string;
  client: { id: string; name: string; slug: string };
  period: string;
  report_version: number;
  state: "open" | "resolved";
  /** The conflict's version, for the optimistic check of a resolution. */
  version: number;
  /** A higher version of the month is held: only "keep" is left. */
  newer_version: number | null;
  /** The kept report was rejected for a candidate: the report that now counts. */
  replaced_by: string | null;
  /** An issued invoice of the month exists: a resolution never changes it. */
  invoiced: boolean;
  totals_visible: boolean;
  kept: ConflictSide;
  candidates: ConflictSide[];
}

export const KEPT = "kept";

const id = (value: string) => encodeURIComponent(value);

export const financeApi = api.injectEndpoints({
  endpoints: (build) => ({
    getConflict: build.query<Conflict, string>({
      query: (conflictId) => `finance/conflicts/${id(conflictId)}/`,
      providesTags: ["FinanceConflicts"],
    }),
    /** `choice`: "kept" or a candidate's id; on the conflict's version (409 `stale_version` if it moved). */
    resolveConflict: build.mutation<Conflict, { id: string; choice: string; version: number }>({
      query: ({ id: conflictId, ...body }) => ({ url: `finance/conflicts/${id(conflictId)}/resolve/`, method: "POST", body }),
      extraOptions: { silent: true },
      invalidatesTags: (_result, error: ApiError | undefined) =>
        error && error.code !== "stale_version" && error.code !== "conflict_closed" ? [] : ["FinanceConflicts", "Alerts"],
    }),
  }),
});

export const { useGetConflictQuery, useResolveConflictMutation } = financeApi;
