import { api } from "@/lib/api/api";

/**
 * A client's library at the video service, as the panel sets it up (backend video/library_requests.py). The panel asks
 * for a job and the ssh-worker does it: a POST answers 202 with the job waiting. Reading needs video.view; every request
 * needs video.manage and, but for a check, a fresh step-up, which the base query asks for on its 403. The routes answer
 * 404 while the switch is off. No secret is ever sent, received or typed here.
 */
export const VIDEO_VIEW = "video.view";
export const VIDEO_MANAGE = "video.manage";

export type LibraryAction = "create" | "check" | "apply" | "connect";
export type LibraryJobState = "queued" | "running" | "done" | "failed" | "unknown";

export interface LibrarySetting {
  name: string;
  group: "protection" | "drm" | "player" | "webhook";
  wanted: unknown;
  found: unknown;
  state: "same" | "differs" | "not_reported";
  /** Whether "Apply settings" puts it right; the others are only shown. */
  applied: boolean;
}

export interface LibraryJob {
  id: string;
  action: LibraryAction;
  state: LibraryJobState;
  failure_code: string;
  library_name: string;
  domains: string[];
  library_id: string | null;
  /** Apply and connect: as read before the change. */
  settings_before: LibrarySetting[];
  /** As last read. */
  settings: LibrarySetting[];
  created_at: string;
  finished_at: string | null;
  /** Whether the test message was asked for at the service; null: this job was not to ask, or no readable answer says; absent: an older API. */
  test_sent?: boolean | null;
}

export interface VideoLibrary {
  /** The client's newest link, unlinked or not (0: never linked): every request names it. */
  library_version: number;
  /** The library linked now; null: none. `job.library_id` is only what that job found or made. */
  library_id: string | null;
  /** When a test message was last asked for, not when it arrived; null: never. */
  connected_at: string | null;
  /** The line to run on the client's server; null without a library or without a main domain. */
  server: { command: string } | null;
  /** The newest job. */
  job: LibraryJob | null;
}

const path = (clientId: string, rest: string) => `video/clients/${encodeURIComponent(clientId)}/library/${rest}`;
/** Refusals that mean the page is behind: it is read again. */
const BEHIND = ["stale_version", "job_active", "already_linked", "not_linked"];
/** What a request changes: the library; also when the page is behind; and the client too when it turns out to be archived. */
const changes = (_result: unknown, error: unknown): ("VideoLibrary" | "Clients")[] => {
  const code = (error as { code?: string } | undefined)?.code ?? "";
  if (code === "client_archived") return ["VideoLibrary", "Clients"];
  return !error || BEHIND.includes(code) ? ["VideoLibrary"] : [];
};

export const videoApi = api.injectEndpoints({
  endpoints: (build) => ({
    getVideoLibrary: build.query<VideoLibrary, string>({
      query: (clientId) => path(clientId, "job/"),
      providesTags: ["VideoLibrary", "Clients"],
      extraOptions: { silent: true },
    }),
    requestLibraryJob: build.mutation<VideoLibrary, { clientId: string; action: LibraryAction; version: number }>({
      query: ({ clientId, action, version }) => ({ url: path(clientId, `${action}/`), method: "POST", body: { version } }),
      extraOptions: { silent: true },
      invalidatesTags: changes,
    }),
    /** Links a library that is already at the service, after a person decided that it is this client's. */
    linkLibrary: build.mutation<unknown, { clientId: string; libraryId: string; version: number }>({
      query: ({ clientId, libraryId, version }) => ({ url: path(clientId, ""), method: "PUT", body: { library_id: libraryId, version } }),
      extraOptions: { silent: true },
      invalidatesTags: changes,
    }),
  }),
});

export const { useGetVideoLibraryQuery, useRequestLibraryJobMutation, useLinkLibraryMutation } = videoApi;
