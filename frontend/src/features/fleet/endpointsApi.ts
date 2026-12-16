import { api } from "@/lib/api/api";

/**
 * GAP 15, panel endpoints (backend deployments/endpoints.py, deployments/endpoints_views.py). Owners only: the API
 * answers 403 owner_required to anyone else. The browser never sends a value: an update always sends the panel's own
 * configured values, and the request names only the scope and the typed confirmation.
 */
export type EndpointsJobState = "queued" | "running" | "done" | "failed";

export interface EndpointsJob {
  id: string;
  action: "show" | "set";
  state: EndpointsJobState;
  /** Why it failed (deployments/endpoints.py FAILURE_CODES); empty unless failed. */
  failure_code: string;
  batch: string | null;
  registry_host: string;
  hooks_base_url: string;
  created_at: string;
  finished_at: string | null;
  exit_status: number | null;
  /** The server's result line, when it parsed (exit_code and status decide; the backup path is shown only). */
  result: { status: string; exit_code: number | null; retagged: number | null; untagged: number | null; agent: string; backup: string } | null;
}

export interface EndpointsView {
  server: { id: string; label: string; status: string };
  client: { id: string; name: string; slug: string } | null;
  /** The panel's own values; `problem` names why they cannot be sent ("" when they can). */
  panel: { registry_host: string; hooks_base_url: string; problem: string };
  /** What the server holds, from its newest result line; null until it was read once. */
  current: { registry_host: string | null; hooks_base_url: string | null; report_url: string | null; monthly_url: string | null; seen_at: string } | null;
  mismatch: ("registry_host" | "hooks_base_url")[];
  latest: EndpointsJob | null;
  /** What to type to confirm each scope. */
  confirm: { server: string; client: string; all: string };
  /** The release whose setup ships the verb. */
  upgrade_from: string;
}

export type EndpointsScope = "server" | "client" | "all";

export interface EndpointsSetAnswer extends EndpointsView {
  queued: { server: { id: string; label: string }; job: string }[];
  skipped: { server: { id: string; label: string }; code: string; message: string }[];
}

export const ENDPOINTS_WORKING: readonly EndpointsJobState[] = ["queued", "running"];
export const ENDPOINTS_POLL_MS = 3_000;

const base = (serverId: string) => `servers/${encodeURIComponent(serverId)}/endpoints/`;

export const endpointsApi = api.injectEndpoints({
  endpoints: (build) => ({
    getEndpoints: build.query<EndpointsView, string>({
      query: (serverId) => base(serverId),
      providesTags: ["Endpoints"],
      extraOptions: { silent: true },
    }),
    showEndpoints: build.mutation<EndpointsView, { serverId: string }>({
      query: ({ serverId }) => ({ url: `${base(serverId)}show/`, method: "POST", body: {} }),
      extraOptions: { silent: true },
      invalidatesTags: ["Endpoints"],
    }),
    // step-up servers.endpoints: the base query asks for a fresh code and sends the request again
    setEndpoints: build.mutation<EndpointsSetAnswer, { serverId: string; scope: EndpointsScope; confirm: string }>({
      query: ({ serverId, ...body }) => ({ url: `${base(serverId)}set/`, method: "POST", body }),
      extraOptions: { silent: true },
      invalidatesTags: ["Endpoints"],
    }),
  }),
});

export const { useGetEndpointsQuery, useShowEndpointsMutation, useSetEndpointsMutation } = endpointsApi;
