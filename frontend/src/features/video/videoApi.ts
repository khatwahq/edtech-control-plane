import { api } from "@/lib/api/api";
import { cancelStepUp } from "@/lib/api/stepUp";

/**
 * A client's library at the video service, as the panel sets it up (backend video/library_requests.py). The panel asks
 * for a job and the ssh-worker does it, the client's server included: a POST answers 202 with the job waiting. Reading needs video.view; every request
 * needs video.manage and, but for a check, a fresh step-up, which the base query asks for on its 403. The routes answer
 * 404 while the switch is off. No secret is ever received here: of the library's key only the last four characters come back.
 * The one that may be sent, once, is apart (libraryKeyApi.ts).
 */
export const VIDEO_VIEW = "video.view";
export const VIDEO_MANAGE = "video.manage";

/** "setup" starts the four steps or goes on at the first that is not done; "rotate" gives the library a new key; "connect" is only of older jobs. */
export type LibraryAction = "setup" | "rotate" | "create" | "check" | "apply" | "connect";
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

export type LibraryStepName = "create" | "settings" | "server" | "test";
/** "waiting": for its turn (no code), or for what `failure_code` names (`not_deployed`, ...); that is not a failure. */
export type LibraryStepState = "waiting" | LibraryJobState;

export interface LibraryServer {
  server: string;
  label: string;
  state: LibraryStepState;
  failure_code: string;
  at: string | null;
}

export interface LibraryStep {
  name: LibraryStepName;
  state: LibraryStepState;
  failure_code: string;
  at: string | null;
  /** The "server" step: every server in service, which all get the values. */
  servers?: LibraryServer[];
}

/** What the client's servers hold now. Never the key itself. */
export interface LibraryConnection {
  connected_at: string | null;
  key_last4: string | null;
  key_set_at: string | null;
  servers: { server: string; label: string; set_at: string | null }[];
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
  /** The four steps of the setup as they are now; absent: an older API, or a job that has none. */
  steps?: LibraryStep[];
  /** What the job cannot get by itself ("library_key"). */
  needs?: string | null;
}

export interface VideoLibrary {
  /** The client's newest link, unlinked or not (0: never linked): every request names it. */
  library_version: number;
  /** The library linked now; null: none. `job.library_id` is only what that job found or made. */
  library_id: string | null;
  /** Null: no server has the library's values yet; absent: an API that cannot set the library up by itself. */
  connection?: LibraryConnection | null;
  /** After a new key: the old one still works until a person deletes it at the service (no API does). */
  old_key?: { last4: string | null; since: string } | null;
  /** An older API's place for `connection.connected_at`. */
  connected_at?: string | null;
  /** Only of an API that cannot set the library up by itself: the line a person runs on the client's server; null without a library or a main domain. */
  server?: { command: string } | null;
  /** The newest job. */
  job: LibraryJob | null;
}

/** When a test message was last asked for, not when it arrived; null: never. */
export const connectedAt = (library: VideoLibrary): string | null => library.connection?.connected_at ?? library.connected_at ?? null;

export const libraryPath = (clientId: string, rest: string) => `video/clients/${encodeURIComponent(clientId)}/library/${rest}`;
/** The step-up of every request about a client's library. */
const LIBRARY_PURPOSE = "video.client";
/** The clients whose library is on the page now, each as often as it is drawn. */
const open = new Map<string, number>();
/**
 * A request of the library's card ends with its page while it waits for the code: the question closes as cancelled, and none is asked for after
 * the page was left. One that is already on its way to the server goes on. Returns what the page calls when it is left.
 */
export function openLibrary(clientId: string): () => void {
  open.set(clientId, (open.get(clientId) ?? 0) + 1);
  return () => {
    open.set(clientId, (open.get(clientId) ?? 1) - 1);
    if (open.get(clientId) === 0) { open.delete(clientId); cancelStepUp(LIBRARY_PURPOSE); }
  };
}
/** How the requests of the card go: it shows their errors itself, and they ask for a code only while it is there. */
export const OF_THE_CARD = { silent: true, whileOpen: (url: string) => [...open.keys()].some((clientId) => url.startsWith(libraryPath(clientId, ""))) };
/** One request at a time for a client, whoever shows the card: "sending" is kept in the store, so it is still there after a page was left and opened again. */
export const oneAtATime = (what: string, clientId: string) => ({ fixedCacheKey: `video-library-${what}:${clientId}` });

/** Refusals that mean the page is behind: it is read again. */
const BEHIND = ["stale_version", "job_active", "already_linked", "not_linked"];
/** What a request changes: the library; also when the page is behind; and the client too when it turns out to be archived. */
export const whatChanged = (_result: unknown, error: unknown): ("VideoLibrary" | "Clients")[] => {
  const code = (error as { code?: string } | undefined)?.code ?? "";
  if (code === "client_archived") return ["VideoLibrary", "Clients"];
  return !error || BEHIND.includes(code) ? ["VideoLibrary"] : [];
};

export const videoApi = api.injectEndpoints({
  endpoints: (build) => ({
    getVideoLibrary: build.query<VideoLibrary, string>({
      query: (clientId) => libraryPath(clientId, "job/"),
      providesTags: ["VideoLibrary", "Clients"],
      extraOptions: { silent: true },
    }),
    requestLibraryJob: build.mutation<VideoLibrary, { clientId: string; action: LibraryAction; version: number }>({
      query: ({ clientId, action, version }) => ({ url: libraryPath(clientId, `${action}/`), method: "POST", body: { version } }),
      extraOptions: OF_THE_CARD,
      invalidatesTags: whatChanged,
    }),
    /** A person deleted the old key at the service: the reminder goes. */
    confirmOldKeyDeleted: build.mutation<unknown, { clientId: string; version: number }>({
      query: ({ clientId, version }) => ({ url: libraryPath(clientId, "old-key-deleted/"), method: "POST", body: { version } }),
      extraOptions: OF_THE_CARD,
      invalidatesTags: whatChanged,
    }),
    /** Links a library that is already at the service, after a person decided that it is this client's. */
    linkLibrary: build.mutation<unknown, { clientId: string; libraryId: string; version: number }>({
      query: ({ clientId, libraryId, version }) => ({ url: libraryPath(clientId, ""), method: "PUT", body: { library_id: libraryId, version } }),
      extraOptions: OF_THE_CARD,
      invalidatesTags: whatChanged,
    }),
  }),
});

export const { useGetVideoLibraryQuery, useRequestLibraryJobMutation, useConfirmOldKeyDeletedMutation, useLinkLibraryMutation } = videoApi;
