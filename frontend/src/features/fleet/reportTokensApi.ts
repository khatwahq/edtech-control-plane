import { api } from "@/lib/api/api";

/** A server's report token as the panel shows it: its public key id and dates, never the token. */
export interface ReportToken {
  key_id: string;
  created_at: string;
  first_used_at: string | null;
  last_used_at: string | null;
  revoked_at: string | null;
  ended: "" | "rotated" | "revoked" | "unconfirmed" | "retired";
  replaces: string | null;
}

/** Issue and rotate answer the new token ONCE: it is shown in a dialog and dropped when the dialog closes. */
export interface IssuedToken {
  token: string;
  key_id: string;
  results: ReportToken[];
}

const path = (serverId: string) => `servers/${encodeURIComponent(serverId)}/report-tokens/`;

export const reportTokensApi = api.injectEndpoints({
  endpoints: (build) => ({
    getReportTokens: build.query<{ results: ReportToken[] }, string>({
      query: (serverId) => path(serverId),
      providesTags: ["ReportTokens"],
    }),
    // Not cached: the answer carries the token, so nothing keeps it after the component that asked unmounts.
    issueReportToken: build.mutation<IssuedToken, { serverId: string; action: "issue" | "rotate" }>({
      query: ({ serverId, action }) => ({ url: `${path(serverId)}${action}/`, method: "POST", body: {} }),
      extraOptions: { silent: true },
      invalidatesTags: (_result, error) => (error ? [] : ["ReportTokens"]),
    }),
    revokeReportTokens: build.mutation<{ results: ReportToken[] }, string>({
      query: (serverId) => ({ url: `${path(serverId)}revoke/`, method: "POST", body: {} }),
      extraOptions: { silent: true },
      invalidatesTags: (_result, error) => (error ? [] : ["ReportTokens"]),
    }),
  }),
});

export const { useGetReportTokensQuery, useIssueReportTokenMutation, useRevokeReportTokensMutation } = reportTokensApi;
