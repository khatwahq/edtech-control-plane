import { api } from "@/lib/api/api";

/** A server's report-signing key (design/finance.md §2.3) as the panel shows it: its public fingerprint and state. */
export interface ReportKey {
  id: string;
  server: string;
  fingerprint: string;
  state: "pending" | "trusted" | "retired" | "revoked";
  first_seen_at: string;
  trusted_at: string | null;
  /** "prepare": trusted by the system from the server's own Prepare server (GAP 4c); "person": by an Owner or a
   * holder of servers.secrets; null: never trusted. */
  trusted_via: "person" | "prepare" | null;
  retired_at: string | null;
  revoked_at: string | null;
  version: number;
}

/** Read by finance readers and holders of servers.secrets; the server checks again. */
export const REPORT_KEY_READERS = ["finance.view", "finance.manage", "servers.secrets"] as const;

export const reportKeysApi = api.injectEndpoints({
  endpoints: (build) => ({
    getReportKeys: build.query<{ results: ReportKey[] }, string>({
      query: (serverId) => `finance/report-keys/?server=${encodeURIComponent(serverId)}`,
      providesTags: ["ReportKeys"],
    }),
  }),
});

export const { useGetReportKeysQuery } = reportKeysApi;
