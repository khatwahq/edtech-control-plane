import { api } from "@/lib/api/api";

/**
 * GAP 4, "Prepare a new server" (docs/design/prepare-server.md; backend deployments/prepare_views.py). Owners only:
 * the API answers 403 owner_required to anyone else. Only public values come back: the provisioning key's public line,
 * fingerprints, the setup's result fields and its scrubbed log. Never a private key.
 */
export type PrepareState =
  | "requested" | "host_key_shown" | "confirmed" | "fetching" | "baseline" | "running" | "app" | "env" | "sites" | "harden" | "closing" | "ok" | "key_left" | "failed";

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
  /** The steps after the setup that have started, in order (backend `STAGES`); `summary` is null until one answered. */
  stages: PrepareStage[];
  /** Whether the release goes on after the setup; false for one before v1.3.1. Absent: a panel server that does not say it yet. */
  steps_after_setup?: boolean;
  root_line_removed: boolean;
  app_dir: string;
  version: number;
}

/** One root step after the setup: its script's result line (status and exit code decide; the rest is shown) and log. */
export interface PrepareStage {
  name: "app" | "env" | "sites" | "harden";
  started_at: string;
  finished_at: string | null;
  exit_status: number | null;
  lost: boolean;
  summary: ({ status: string; exit_code: number; changed: number | null; reason: string } & Record<string, string | number | null>) | null;
  log: string;
}

export interface PrepareView {
  server: {
    id: string; label: string; status: string; address: string; ssh_host_key_fingerprint: string;
    host_hold_until: string | null; client: { id: string; name: string; slug: string } | null; archived: boolean;
  };
  provisioning_key: { public_key: string; fingerprint: string; expires_at: string | null } | null;
  edtech_ops_key: { fingerprint: string } | null;
  /** The newest "make the keys" and how it went; left out by a backend that only has the host commands. */
  keys_request?: { state: "requested" | "ok" | "failed"; failure_code: string; requested_at: string; finished_at: string | null } | null;
  from_configured: boolean;
  /** What a request would be refused with now, in its order; empty: it may be made. */
  blockers: string[];
  releases: { id: string; tag: string }[];
  /** Verified releases not offered, with the reason's code (`baseline_missing`: built before the baseline). */
  refused_releases: { tag: string; code: string }[];
  host_commands: { provisioning_key: string; edtech_ops_key: string };
  prepare: PrepareRun | null;
}

/** The states in which a worker is busy: the dialog asks again every few seconds while one lasts. */
export const WORKING: readonly PrepareState[] = ["requested", "fetching", "baseline", "running", "app", "env", "sites", "harden", "closing"];
export const PREPARE_POLL_MS = 3_000;

/** Where the next step lives: the client's Deployments tab offers "First deploy with features file" (GAP 11b). */
export const firstDeployPath = (clientId: string) => `/clients/${encodeURIComponent(clientId)}?tab=platform`;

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
    // step-up deploy.provision; the ssh-worker makes the keys, so the answer only says that it was asked
    makeServerKeys: build.mutation<PrepareView, { serverId: string; replace?: boolean }>({
      query: ({ serverId, replace }) => ({ url: `${base(serverId)}keys/`, method: "POST", body: replace ? { new_provisioning_key: true } : {} }),
      extraOptions: { silent: true },
      invalidatesTags: ["Prepare"],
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
    cancelPrepare: build.mutation<PrepareView, { serverId: string; prepareId: string }>({
      query: ({ serverId, prepareId }) => ({ url: step(serverId, prepareId, "cancel"), method: "POST", body: {} }),
      extraOptions: { silent: true },
      invalidatesTags: ["Prepare"],
    }),
  }),
});

export const {
  useGetPrepareQuery, useRequestPrepareMutation, useConfirmHostKeyMutation, useRunPrepareMutation,
  useRemovePrepareKeyMutation, useCancelPrepareMutation, useMakeServerKeysMutation,
} = prepareApi;
