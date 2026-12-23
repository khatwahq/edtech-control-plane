import { api } from "@/lib/api/api";

/** One check of the go-live checklist (backend deployments.golive.checklist): `code` names it, `ok` is its state. */
export interface GoLiveCheck {
  code: string;
  ok: boolean;
  /** Only the off-site backup check: an Owner may go live anyway, with a written reason. */
  owner_may_override?: boolean;
}

export interface GoLiveState {
  stage: "uat" | "live";
  went_live_at: string | null;
  offsite_backup_waived: boolean;
  checklist: GoLiveCheck[];
  record: { signed_off_on: string; signoff_note: string; offsite_backup: boolean; override_reason: string; actor: string; created_at: string } | null;
}

export interface GoLiveInput { confirm: string; signed_off_on: string; signoff_note: string; override_reason?: string }

export const goLiveApi = api.injectEndpoints({
  endpoints: (build) => ({
    getGoLive: build.query<GoLiveState, string>({
      query: (clientId) => `clients/${encodeURIComponent(clientId)}/go-live/`,
      providesTags: ["Clients", "Servers"],
      extraOptions: { silent: true },
    }),
    // step-up clients.go_live: the base query asks for a fresh code and sends the request again
    goLive: build.mutation<GoLiveState, { clientId: string } & GoLiveInput>({
      query: ({ clientId, ...body }) => ({ url: `clients/${encodeURIComponent(clientId)}/go-live/`, method: "POST", body }),
      extraOptions: { silent: true },
      invalidatesTags: ["Clients", "Servers"],
    }),
  }),
});

export const { useGetGoLiveQuery, useGoLiveMutation } = goLiveApi;
