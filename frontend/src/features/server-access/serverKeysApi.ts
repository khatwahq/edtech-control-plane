import type { AppDispatch } from "@/app/store";

import { serverAccessApi } from "./serverAccessApi";

/**
 * People's SSH keys on ONE running server (backend servers/<id>/access/, contract SERVER_ACCESS_API.md v1.2): only the login
 * `deploy`, never root. The panel asks, and a job does it on the server. The one place with this API's types and calls.
 */
export interface ServerPerson {
  id: string;
  name: string;
  type: string;
  fingerprint: string;
  /** false: taken off the list, and still on this server. */
  on_list: boolean;
  /** false: put there by hand, so the panel cannot take it off. */
  can_remove: boolean;
  /** false: an RSA key. Servers take ed25519 and ecdsa only. */
  can_add: boolean;
  /** `unknown`: the server was never read, or what was sent there since has no sure end. `waiting`: for a second Owner (never sent today). */
  state: "on" | "off" | "waiting" | "adding" | "removing" | "unclear" | "unknown";
  added_on: string | null;
}

/** On the server, and of no person of the list. */
export interface OtherKey {
  fingerprint: string | null;
  type: string | null;
  label: string | null;
  /** Added from the panel, which has lost its own record of it. */
  can_remove: boolean;
}

export interface LastChange {
  action: "add" | "remove";
  name: string | null;
  fingerprint: string;
  state: "queued" | "running" | "done" | "failed" | "unclear" | "waiting";
  reason: string | null;
  by: string;
  /** When it ended; until then, when it was asked for. */
  at: string;
}

export interface ServerKeys {
  /** `not_offered`: the server's scripts are too old. */
  state: "known" | "never_read" | "not_offered" | "unreachable";
  read_at: string | null;
  people: ServerPerson[];
  other_keys: OtherKey[];
  /** Further lines written by hand that are not in `other_keys`. */
  other_keys_more: number;
  job: { id: string; action: "show" | "add" | "remove"; state: "queued" | "running"; at: string } | null;
  last_change: LastChange | null;
}

/** What is asked for. A new person joins the list too. */
export type NewKey = { key_id: string } | { name: string; public_key: string };

const path = (serverId: string, rest = "") => `servers/${encodeURIComponent(serverId)}/access/${rest}`;
const ofServer = (id: string) => ({ type: "ServerAccess", id }) as const;
const LIST = { type: "ServerAccess", id: "LIST" } as const;

export const serverKeysApi = serverAccessApi.injectEndpoints({
  endpoints: (build) => {
    /** Each POST answers with the body of the GET: it is the newest there is, so it takes the page's place at once. */
    const post = <Arg extends { serverId: string }>(action: string, body: (arg: Arg) => unknown) => build.mutation<ServerKeys, Arg>({
      query: (arg) => ({ url: path(arg.serverId, `${action}/`), method: "POST", body: body(arg) }),
      extraOptions: { silent: true },
      onQueryStarted: async ({ serverId }, { dispatch, queryFulfilled }) => {
        const answer = await queryFulfilled.catch(() => undefined);
        if (answer) void dispatch(serverKeysApi.util.upsertQueryData("getServerKeys", serverId, answer.data));
      },
      // refused or lost: what the page shows may be behind
      invalidatesTags: (_result, error, { serverId }) => (error ? [ofServer(serverId)] : [LIST]),
    });
    return {
      getServerKeys: build.query<ServerKeys, string>({
        query: (serverId) => path(serverId),
        providesTags: (_result, _error, serverId) => [ofServer(serverId)],
        extraOptions: { silent: true },
      }),
      refreshServerKeys: post<{ serverId: string }>("refresh", () => ({})),
      // both need a step-up (servers.access): the base query asks for a fresh code and sends the request again
      addServerKey: post<{ serverId: string; key: NewKey }>("add", ({ key }) => key),
      removeServerKey: post<{ serverId: string; fingerprint: string }>("remove", ({ fingerprint }) => ({ fingerprint })),
    };
  },
});

/**
 * How it stands now, by a read that began after `since`: one already under way may have been answered before a change
 * arrived, so it does not count. null: it could not be read.
 */
export const keysSince = (serverId: string, since: number) => async (dispatch: AppDispatch): Promise<ServerKeys | null> => {
  for (;;) {
    const read = await dispatch(serverKeysApi.endpoints.getServerKeys.initiate(serverId, { forceRefetch: true, subscribe: false }));
    if ((read.startedTimeStamp ?? since) >= since) return read.isSuccess ? read.data : null;
  }
};

/** The newest read there is, also before the page has drawn it. */
export const keysNow = (serverId: string) => (_dispatch: AppDispatch, getState: () => unknown) => {
  const select = serverKeysApi.endpoints.getServerKeys.select(serverId);
  return select(getState() as Parameters<typeof select>[0]).data;
};

export const { useGetServerKeysQuery, useRefreshServerKeysMutation, useAddServerKeyMutation, useRemoveServerKeyMutation } = serverKeysApi;
