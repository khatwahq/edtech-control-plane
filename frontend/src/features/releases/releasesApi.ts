import { staleCurrent } from "@/features/rbac/rbacApi";
import type { Page } from "@/features/fleet/fleetApi";
import { api } from "@/lib/api/api";
import type { ApiError } from "@/lib/api/errors";

/**
 * A platform release as the panel recorded it from GitHub (decision 18). A record only: nothing here is trusted for a
 * deployment until the signed release manifest exists. No release notes or other free text from GitHub are stored.
 */
export interface Release {
  id: string;
  tag: string;
  /** The first commit seen for this tag, kept for good. */
  commit_sha: string;
  published_at: string | null;
  prerelease: boolean;
  html_url: string;
  withdrawn: boolean;
  /** The tag later pointed at a different commit than the one first recorded. */
  integrity_alert: boolean;
  first_seen_at: string;
  version: number;
  /** Whether it may be deployed as far as the release itself says (the pre-checks' own rule), and the code of what is missing. */
  ready: boolean;
  not_ready_reason: string | null;
  /** How many clients run it now; left out for a person who may not read servers. */
  clients_count?: number;
}

/**
 * A client's images rebuilt by the platform under the same version (GAP 8b). The panel keeps them in the registry under
 * `tag` (`<version>-r<N>`); the client's servers keep the old images until an Owner accepts it and deploys the version to them again.
 */
export interface ReleaseRebuild {
  id: string;
  slug: string;
  number: number;
  tag: string;
  state: "pending" | "accepted" | "superseded";
  old_frontend_digest: string;
  old_dashboard_digest: string;
  new_frontend_digest: string;
  new_dashboard_digest: string;
  created_at: string;
  accepted_by: string | null;
  accepted_at: string | null;
  superseded_at: string | null;
  version: number;
}

export type PollErrorCode = "" | "network" | "rate_limited" | "unauthorized" | "bad_response" | "not_configured";

export interface PollState {
  last_attempt_at: string | null;
  last_success_at: string | null;
  last_error_code: PollErrorCode;
  consecutive_failures: number;
  releases_seen: number;
}

export interface PollOutcome {
  new: number;
  unchanged: number;
  ignored: number;
  alerts: number;
  state: PollState;
}

export type ReleaseFilters = Record<"search" | "prerelease" | "withdrawn" | "integrity_alert", string> & { ready?: string; page: number; page_size?: number };

export const releasesApi = api.injectEndpoints({
  endpoints: (build) => ({
    getReleases: build.query<Page<Release>, ReleaseFilters>({
      query: (filters) => {
        const params = new URLSearchParams();
        for (const [key, value] of Object.entries(filters)) if (value && !(key === "page" && value === 1)) params.set(key, String(value));
        const search = params.toString();
        return search ? `releases/?${search}` : "releases/";
      },
      providesTags: ["Releases"],
      extraOptions: { silent: true },
    }),
    getRelease: build.query<Release, string>({
      query: (id) => `releases/${encodeURIComponent(id)}/`,
      providesTags: ["Releases"],
      extraOptions: { silent: true },
    }),
    getReleaseRebuilds: build.query<ReleaseRebuild[], string>({
      query: (id) => `releases/${encodeURIComponent(id)}/rebuilds/`,
      providesTags: ["ReleaseRebuilds"],
      extraOptions: { silent: true },
    }),
    /** An Owner only, with a step-up (`releases.accept_rebuild`; the step-up dialog asks for it on 403). */
    acceptRebuild: build.mutation<ReleaseRebuild, { release: string; rebuild: string; version: number }>({
      query: ({ release, rebuild, version }) => ({
        url: `releases/${encodeURIComponent(release)}/rebuilds/${encodeURIComponent(rebuild)}/accept/`, method: "POST", body: { version },
      }),
      extraOptions: { silent: true },
      // a refusal may come from a rebuild that changed meanwhile (superseded): read the list again either way
      invalidatesTags: ["ReleaseRebuilds", "Releases"],
    }),
    getPollState: build.query<PollState, void>({
      query: () => "releases/poll/",
      providesTags: ["ReleasePoll"],
      extraOptions: { silent: true },
    }),
    /** releases.manage. 429 `throttled` with `retry_after` while the 60 s cooldown runs; 502/503 when the poll failed. */
    checkReleasesNow: build.mutation<PollOutcome, void>({
      query: () => ({ url: "releases/poll/", method: "POST", body: {} }),
      extraOptions: { silent: true },
      // A failed poll changes the poll state too; a refused one (cooldown) changed nothing, so nothing is re-read.
      invalidatesTags: (_result, error: ApiError | undefined) => (error?.status === 429 ? [] : ["Releases", "ReleasePoll"]),
    }),
    setWithdrawn: build.mutation<Release, { id: string; version: number; withdrawn: boolean }>({
      query: ({ id, version, withdrawn }) => ({
        url: `releases/${encodeURIComponent(id)}/${withdrawn ? "withdraw" : "restore"}/`, method: "POST", body: { version },
      }),
      extraOptions: { silent: true },
      invalidatesTags: (_result, error: ApiError | undefined) => (error ? [] : ["Releases"]),
    }),
  }),
});

releasesApi.enhanceEndpoints({
  endpoints: {
    setWithdrawn: {
      async onQueryStarted(_args, { dispatch, queryFulfilled }) {
        // 409 stale_version carries the release as it is now: show it at once, for the person to decide again.
        const current = await queryFulfilled.then(() => undefined, (failure: { error?: unknown }) => staleCurrent<Release>(failure.error));
        if (current) dispatch(releasesApi.util.upsertQueryData("getRelease", current.id, current));
      },
    },
    checkReleasesNow: {
      async onQueryStarted(_args, { dispatch, queryFulfilled }) {
        const outcome = await queryFulfilled.then(({ data }) => data, () => undefined);
        if (outcome) dispatch(releasesApi.util.upsertQueryData("getPollState", undefined, outcome.state));
      },
    },
  },
});

export const {
  useGetReleasesQuery, useGetReleaseQuery, useGetPollStateQuery, useCheckReleasesNowMutation, useSetWithdrawnMutation,
  useGetReleaseRebuildsQuery, useAcceptRebuildMutation,
} = releasesApi;
