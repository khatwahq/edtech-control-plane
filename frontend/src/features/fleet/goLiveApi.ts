import { api } from "@/lib/api/api";

/** One check of the live gate (backend deployments.golive.live_gate): the same list the transition runs again. */
export interface GateCheck {
  key: "stage_uat" | "may_receive_updates" | "server_running" | "offsite_backup" | "uat_signoff" | "image_integrity" | string;
  label: string;
  ok: boolean;
  /** Why it passes or fails, in plain words, from the server. */
  reason: string;
}

/** GET /api/clients/<id>/go-live/: the client's stage and the live gate, for every client reader. */
export interface LiveGate {
  client: string;
  stage: "uat" | "live";
  /** The client's version: going live names it. */
  version: number;
  checks: GateCheck[];
  /** Every check passes: only then may the client go live. */
  met: boolean;
  /** Never allowed (SECURITY_AND_PERMISSIONS.md §4.4: nothing sets a client back from live), with the reason. */
  back_to_uat: { allowed: boolean; reason: string };
}

export interface GoLiveResult {
  client: { id: string; stage: "uat" | "live"; version: number };
}

const path = (clientId: string) => `clients/${encodeURIComponent(clientId)}/go-live/`;

export const goLiveApi = api.injectEndpoints({
  endpoints: (build) => ({
    getLiveGate: build.query<LiveGate, string>({
      query: (clientId) => path(clientId),
      providesTags: ["Clients"],
      extraOptions: { silent: true },
    }),
    // clients.manage, with a step-up (purpose clients.go_live): the base query asks for a fresh code and sends it again.
    goLive: build.mutation<GoLiveResult, { clientId: string; version: number; confirm: string }>({
      query: ({ clientId, ...body }) => ({ url: path(clientId), method: "POST", body }),
      extraOptions: { silent: true },
      // done, or refused because the client or the gate changed meanwhile: reload the client and its gate
      invalidatesTags: (_result, error) => {
        const code = (error as { code?: string } | undefined)?.code;
        if (!error) return ["Clients", "Deployments"];
        return code === "stale_version" || code === "live_gate_not_met" || code === "already_live" ? ["Clients"] : [];
      },
    }),
  }),
});

export const { useGetLiveGateQuery, useGoLiveMutation } = goLiveApi;
