import { useStore } from "react-redux";

import { api } from "@/lib/api/api";

/**
 * One request at a time about a client's library, whoever shows the card. From the press until a read that began after the
 * answer has arrived, the store holds that something was sent; so it is still held after the page was left and opened again.
 * Only that fact is held, never what was sent.
 */
export interface HeldRequest {
  id: string;
  /** "unread": answered, but the read after it failed. */
  state: "sending" | "answered" | "unread";
  /** No answer of the panel's API came back: nobody knows whether it took the request. */
  lost: boolean;
}

const heldApi = api.injectEndpoints({
  endpoints: (build) => ({
    /** Not a request: a place in the store, which signing out empties with the rest. */
    libraryRequest: build.query<HeldRequest | null, string>({ queryFn: () => ({ data: null }), keepUnusedDataFor: Infinity }),
  }),
});

type Dispatch = (action: ReturnType<typeof heldApi.util.upsertQueryEntries> | ReturnType<typeof api.util.invalidateTags>) => unknown;
const hold = (dispatch: Dispatch, clientId: string, value: HeldRequest | null) => dispatch(heldApi.util.upsertQueryEntries([{ endpointName: "libraryRequest", arg: clientId, value }]));
const heldIn = (state: unknown, clientId: string) => heldApi.endpoints.libraryRequest.select(clientId)(state as Parameters<ReturnType<typeof heldApi.endpoints.libraryRequest.select>>[0]).data ?? null;

/** Refusals that mean the page is behind: it is read again. */
const BEHIND = ["stale_version", "job_active", "already_linked", "not_linked", "client_archived", "no_old_key"];
/** The answer was lost (no network, a time limit, a fault of the server): the request may have been taken all the same. */
export const isLost = (error: unknown) => {
  const status = (error as { status?: number } | null | undefined)?.status;
  return status === undefined || status === 0 || status >= 500;
};

interface Lifecycle { dispatch: Dispatch; getState: () => unknown; requestId: string; queryFulfilled: Promise<unknown> }

/** `onQueryStarted` of every request that changes the library. It asks for the read itself, after it noted the answer: a tag of the endpoint would start it before. */
export async function holdRequest({ clientId }: { clientId: string }, { dispatch, requestId: id, queryFulfilled }: Lifecycle) {
  hold(dispatch, clientId, { id, state: "sending", lost: false });
  let lost = false, code = "";
  try {
    await queryFulfilled;
  } catch (failure) {
    const { error } = failure as { error?: { status?: number; code?: string } };
    lost = isLost(error);
    code = error?.code ?? "";
    if (!lost && !BEHIND.includes(code)) return void hold(dispatch, clientId, null); // refused: nothing was taken, and nothing changed
  }
  hold(dispatch, clientId, { id, state: "answered", lost });
  dispatch(api.util.invalidateTags(code === "client_archived" ? ["VideoLibrary", "Clients"] : ["VideoLibrary"]));
}

/** `onQueryStarted` of the library's read: only one that began after the answer lets the next request go. */
export async function releaseAfterRead(clientId: string, { dispatch, getState, queryFulfilled }: Lifecycle) {
  const held = heldIn(getState(), clientId);
  if (!held || held.state === "sending") return void queryFulfilled.catch(() => {});
  const same = () => heldIn(getState(), clientId)?.id === held.id;
  if (held.state === "unread") hold(dispatch, clientId, { ...held, state: "answered" });
  try {
    await queryFulfilled;
    if (same()) hold(dispatch, clientId, null);
  } catch {
    if (same()) hold(dispatch, clientId, { ...held, state: "unread" });
  }
}

/** What is held for this client, and `once`: it sends only while nothing is, also for two presses before the page is drawn again (null: not sent). */
export function useHeldRequest(clientId: string) {
  const store = useStore();
  const held = heldApi.endpoints.libraryRequest.useQueryState(clientId).currentData ?? null; // `data` would still be the last client's
  return { held, once: <T,>(send: () => T): T | null => (heldIn(store.getState(), clientId) ? null : send()) };
}
