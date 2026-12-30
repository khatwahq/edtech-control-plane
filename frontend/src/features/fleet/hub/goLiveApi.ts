import { api } from "@/lib/api/api";

/** One check of the go-live checklist (backend deployments.golive.checklist): `code` names it, `ok` is its state. */
export interface GoLiveCheck {
  code: string;
  ok: boolean;
  /** Only the off-site backup check: an Owner may go live anyway, with a written reason. */
  owner_may_override?: boolean;
}

/** The latest attempt to remove a server's demo data before going live (backend deployments.purge.data). */
export interface DemoPurge {
  /** queued/running while the servers work; done once every server answered; failed: the client stays in UAT. */
  state: string;
  failure_code: string;
  created_at: string;
  finished_at: string | null;
  /** `deleted`: what the server says it removed, by model (empty when nothing was, or when its answer was lost). */
  servers: { server: string; label: string; state: string; failure_code: string; deleted?: Record<string, number>; /** The answer to the removal was lost: the data may be gone. */ may_have_removed?: boolean }[];
}

/** The latest read-only question to a server: can it be marked live? (`none`: never asked). */
export interface GoLiveServerCheck { server: string; label: string; state: string; failure_code: string; checked_at: string | null }

export interface GoLiveState {
  stage: "uat" | "live";
  went_live_at: string | null;
  offsite_backup_waived: boolean;
  checklist: GoLiveCheck[];
  /** Absent from a server that cannot ask: go-live then stays off, since the demo data would be removed for nothing. */
  server_checks?: GoLiveServerCheck[];
  /** The latest demo-data purge of this client's go-live, or null if none was asked. */
  demo_purge?: DemoPurge | null;
  record: { signed_off_on: string; signoff_note: string; offsite_backup: string; override_reason: string; actor: string; created_at: string } | null;
}

export interface GoLiveInput { confirm: string; signed_off_on: string; signoff_note: string; override_reason?: string }

export const goLiveApi = api.injectEndpoints({
  endpoints: (build) => ({
    getGoLive: build.query<GoLiveState, string>({
      query: (clientId) => `clients/${encodeURIComponent(clientId)}/go-live/`,
      providesTags: ["Clients", "Servers"],
      extraOptions: { silent: true },
    }),
    /** Ask every server of the client whether it can be marked live. Read-only on the servers: no fresh code. */
    checkGoLiveServers: build.mutation<unknown, string>({
      query: (clientId) => ({ url: `clients/${encodeURIComponent(clientId)}/go-live/check/`, method: "POST" }),
      extraOptions: { silent: true },
      invalidatesTags: ["Clients"],
    }),
    // step-up clients.go_live: the base query asks for a fresh code and sends the request again
    goLive: build.mutation<GoLiveState, { clientId: string } & GoLiveInput>({
      query: ({ clientId, ...body }) => ({ url: `clients/${encodeURIComponent(clientId)}/go-live/`, method: "POST", body }),
      extraOptions: { silent: true },
      // the 202 already says that it runs: the form gives way to the progress at once, so nobody can send it twice
      async onQueryStarted({ clientId }, { dispatch, queryFulfilled }) {
        const answer = await queryFulfilled.catch(() => null);
        if (answer) dispatch(goLiveApi.util.upsertQueryData("getGoLive", clientId, answer.data));
      },
      invalidatesTags: ["Clients", "Servers"],
    }),
  }),
});

export const { useCheckGoLiveServersMutation, useGetGoLiveQuery, useGoLiveMutation } = goLiveApi;
