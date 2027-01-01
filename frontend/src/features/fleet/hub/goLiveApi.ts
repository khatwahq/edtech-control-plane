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
  servers: DemoPurgeServer[];
}

/** One server in that attempt. The last three say what became of its data; absent from an older panel, so not known. */
export interface DemoPurgeServer {
  server: string;
  label: string;
  state: string;
  failure_code: string;
  /** Rows deleted, by kind: filled only when the server said that it removed its demo data. */
  deleted?: Record<string, number>;
  /** The backup the server took before removing: also there when its answer was then refused. */
  backup_id?: string;
  /** The removal may have run and nobody can tell. */
  may_have_removed?: boolean;
  /** The server confirmed that it removed its demo data in this attempt. Absent from an older panel. */
  applied?: boolean;
  /** Rows its dry run would remove, by kind. */
  planned?: Record<string, number>;
  /** Whether the server is marked live, over every attempt: yes, maybe, no. `state` done does not say it. Absent: not known, and nothing is said. */
  marked_live?: string;
}

/** The latest read-only question to a server: can it be marked live? (`none`: never asked). */
export interface GoLiveServerCheck { server: string; label: string; state: string; failure_code: string; checked_at: string | null;
  /** What the server itself says: "uat", "live", or "" when that is not known now. Absent from an older panel. */
  stage?: string }

export interface GoLiveState {
  stage: "uat" | "live";
  went_live_at: string | null;
  offsite_backup_waived: boolean;
  checklist: GoLiveCheck[];
  /** Absent from a server that cannot ask: go-live then stays off, since the demo data would be removed for nothing. */
  server_checks?: GoLiveServerCheck[];
  /** Every server says it is live and the client is not: an Owner may write down the go-live done by hand. Absent from an older panel: not offered. */
  can_record_by_hand?: boolean;
  /** Whether demo data was removed in ANY attempt, on any server: no, yes, maybe. Absent: not known, so maybe. */
  demo_data_removed?: string;
  /** The latest demo-data purge of this client's go-live, or null if none was asked. */
  demo_purge?: DemoPurge | null;
  record: { signed_off_on: string; signoff_note: string; offsite_backup: string; override_reason: string; actor: string; created_at: string;
    /** Done on the servers by hand and written down afterwards: `override_reason` then says why. Absent from an older panel. */
    by_hand?: boolean } | null;
}

export interface GoLiveInput { confirm: string; signed_off_on: string; signoff_note: string; override_reason?: string }

/** A go-live that an Owner did by hand on the client's servers. Every field is required. */
export interface GoLiveRecordInput { confirm: string; went_live_on: string; signed_off_on: string; signoff_note: string; reason: string; demo_data_removed: boolean }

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
    // step-up clients.go_live too. Nothing runs on any server: the 200 already holds the record
    recordGoLive: build.mutation<GoLiveState, { clientId: string } & GoLiveRecordInput>({
      query: ({ clientId, ...body }) => ({ url: `clients/${encodeURIComponent(clientId)}/go-live/record/`, method: "POST", body }),
      extraOptions: { silent: true },
      async onQueryStarted({ clientId }, { dispatch, queryFulfilled }) {
        const answer = await queryFulfilled.catch(() => null);
        if (answer) dispatch(goLiveApi.util.upsertQueryData("getGoLive", clientId, answer.data));
      },
      // after a refusal the form reads the go-live state again itself; reading the client too could close the form and lose what was typed
      invalidatesTags: (answer) => (answer ? ["Clients", "Servers"] : []),
    }),
  }),
});

export const { useCheckGoLiveServersMutation, useGetGoLiveQuery, useGoLiveMutation, useRecordGoLiveMutation } = goLiveApi;
