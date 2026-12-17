import { api } from "@/lib/api/api";

/**
 * GAP 4, "Prepare a new server" (docs/design/prepare-server.md; backend deployments/prepare_views.py). Owners only:
 * the API answers 403 owner_required to anyone else. Only public values come back: the provisioning key's public line,
 * fingerprints, the setup's result fields and its scrubbed log. Never a private key.
 */
export type PrepareState =
  | "requested" | "host_key_shown" | "confirmed" | "fetching" | "baseline" | "running" | "closing" | "ok" | "key_left" | "failed"
  | "abandoned";

/**
 * GAP 4b: the summary of the platform's server-baseline.sh result line, run before the setup (null until it ran). Only
 * status and exit_code decided; the rest is shown. `installed` is the count of packages it installed; `reason` is the
 * server's own words, scrubbed.
 */
export interface BaselineSummary {
  status: string;
  exit_code: number | null;
  changed: number | null;
  installed: number | null;
  docker: string;
  compose: string;
  swap: string;
  ssh_include: string;
  timezone: string;
  reason: string;
}

export interface PrepareRun {
  id: string;
  state: PrepareState;
  /** Why it failed (deployments/provisioning.py FAILURE_CODES); empty unless failed. */
  failure_code: string;
  release: { id: string; tag: string };
  presented_fingerprint: string;
  confirmed_fingerprint: string;
  created_at: string;
  confirmed_at: string | null;
  started_at: string | null;
  finished_at: string | null;
  deadline: string | null;
  exit_status: number | null;
  lost: boolean;
  /** The setup's own result line (status and exit_code decide; the rest is shown). */
  result: { status: string; exit_code: number | null; changed: number | null; floor: string; release_key: string; reason: string };
  log: string;
  baseline: BaselineSummary | null;
  baseline_exit_status: number | null;
  /** The baseline's own output, scrubbed (secrets removed), the end only. */
  baseline_log: string;
  root_line_removed: boolean;
  /** FINDING-11: when this (failed) prepare was abandoned, and whether the panel did it by itself (no Owner). */
  abandoned_at: string | null;
  abandoned_automatically: boolean;
  /**
   * "Abandon this prepare": `refusal` is "" when an Owner may use it now, else the code the server would refuse with;
   * `auto_at` is when the panel abandons this failed prepare by itself if nobody runs it again (null: never).
   */
  abandon: { refusal: string; auto_at: string | null };
  app_dir: string;
  version: number;
}

export interface PrepareView {
  server: {
    id: string; label: string; status: string; address: string; ssh_host_key_fingerprint: string;
    host_hold_until: string | null; client: { id: string; name: string; slug: string } | null; archived: boolean;
  };
  provisioning_key: { public_key: string; fingerprint: string; expires_at: string | null } | null;
  edtech_ops_key: { fingerprint: string } | null;
  from_configured: boolean;
  releases: { id: string; tag: string }[];
  /** Verified releases not offered, with the reason's code (`baseline_missing`: built before the baseline). */
  refused_releases: { tag: string; code: string }[];
  host_commands: { provisioning_key: string; edtech_ops_key: string };
  prepare: PrepareRun | null;
}

/** The states in which a worker is busy: the dialog asks again every few seconds while one lasts. */
export const WORKING: readonly PrepareState[] = ["requested", "fetching", "baseline", "running", "closing"];
export const PREPARE_POLL_MS = 3_000;

/** Where the next step lives: the client's Deployments tab offers "First deploy with features file" (GAP 11b). */
export const firstDeployPath = (clientId: string) => `/clients?client=${encodeURIComponent(clientId)}&tab=deployments`;

const base = (serverId: string) => `servers/${encodeURIComponent(serverId)}/prepare/`;
const step = (serverId: string, prepareId: string, name: string) => `${base(serverId)}${encodeURIComponent(prepareId)}/${name}/`;

export const prepareApi = api.injectEndpoints({
  endpoints: (build) => ({
    getPrepare: build.query<PrepareView, string>({
      query: (serverId) => base(serverId),
      providesTags: ["Prepare"],
      extraOptions: { silent: true },
    }),
    // step-up deploy.provision: the base query asks for a fresh code and sends the request again
    requestPrepare: build.mutation<PrepareView, { serverId: string; release: string; confirm: string }>({
      query: ({ serverId, ...body }) => ({ url: base(serverId), method: "POST", body }),
      extraOptions: { silent: true },
      invalidatesTags: ["Prepare", "Servers"],
    }),
    // step-up servers.set_host_key (it pins the fingerprint, with the 1-hour hold)
    confirmHostKey: build.mutation<PrepareView, { serverId: string; prepareId: string; fingerprint: string }>({
      query: ({ serverId, prepareId, fingerprint }) => ({ url: step(serverId, prepareId, "confirm-host-key"), method: "POST", body: { fingerprint } }),
      extraOptions: { silent: true },
      invalidatesTags: ["Prepare", "Servers"],
    }),
    runPrepare: build.mutation<PrepareView, { serverId: string; prepareId: string; confirm: string }>({
      query: ({ serverId, prepareId, confirm }) => ({ url: step(serverId, prepareId, "run"), method: "POST", body: { confirm } }),
      extraOptions: { silent: true },
      invalidatesTags: ["Prepare"],
    }),
    removePrepareKey: build.mutation<PrepareView, { serverId: string; prepareId: string; confirm: string }>({
      query: ({ serverId, prepareId, confirm }) => ({ url: step(serverId, prepareId, "remove-key"), method: "POST", body: { confirm } }),
      extraOptions: { silent: true },
      invalidatesTags: ["Prepare"],
    }),
    // FINDING-11: step-up deploy.provision; the panel removes its root key line, checks root refuses it, destroys it
    abandonPrepare: build.mutation<PrepareView, { serverId: string; prepareId: string; confirm: string }>({
      query: ({ serverId, prepareId, confirm }) => ({ url: step(serverId, prepareId, "abandon"), method: "POST", body: { confirm } }),
      extraOptions: { silent: true },
      invalidatesTags: ["Prepare"],
    }),
    cancelPrepare: build.mutation<PrepareView, { serverId: string; prepareId: string }>({
      query: ({ serverId, prepareId }) => ({ url: step(serverId, prepareId, "cancel"), method: "POST", body: {} }),
      extraOptions: { silent: true },
      invalidatesTags: ["Prepare"],
    }),
  }),
});

export const {
  useGetPrepareQuery, useRequestPrepareMutation, useConfirmHostKeyMutation, useRunPrepareMutation,
  useRemovePrepareKeyMutation, useCancelPrepareMutation, useAbandonPrepareMutation,
} = prepareApi;
