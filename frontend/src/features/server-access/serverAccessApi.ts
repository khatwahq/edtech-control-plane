import type { AppDispatch } from "@/app/store";
import { api } from "@/lib/api/api";

/** `archived`: archived or decommissioned. The panel does not connect to it, and the key may open it all the same. */
export interface KeyServer { id: string; label: string; archived: boolean }

/** One person's PUBLIC key (backend fleet/access_key_views.py). The panel never sees or keeps a private key. */
export interface AccessKey {
  id: string;
  name: string;
  type: string;
  fingerprint: string;
  added_by: string;
  added_at: string;
  removed_by: string | null;
  removed_at: string | null;
  /** The servers that have it or may have it. A key taken off the list only stays there until it is taken off that server too. */
  servers: KeyServer[];
}

export interface ServerAccess {
  keys: AccessKey[];
  /** Taken off the list, and still on a server. */
  removed: AccessKey[];
}

export const serverAccessApi = api.enhanceEndpoints({ addTagTypes: ["ServerAccess"] }).injectEndpoints({
  endpoints: (build) => ({
    getServerAccess: build.query<ServerAccess, void>({ query: () => "server-access/", providesTags: ["ServerAccess", { type: "ServerAccess", id: "LIST" }] }),
    addAccessKey: build.mutation<AccessKey, { name: string; public_key: string }>({
      query: (body) => ({ url: "server-access/", method: "POST", body }),
      extraOptions: { silent: true },
      invalidatesTags: (_result, error) => (error ? [] : ["ServerAccess"]),
    }),
    /** Off the list only. `servers` of the answer: where the key is or may be at that moment. */
    removeAccessKey: build.mutation<AccessKey, string>({
      query: (id) => ({ url: `server-access/${encodeURIComponent(id)}/remove/`, method: "POST", body: {} }),
      extraOptions: { silent: true },
      invalidatesTags: ["ServerAccess"], // someone else may have removed it already
    }),
    /**
     * Somebody leaves: off the list, and one removal per server where the key is or may be; also for somebody who is off
     * the list already. `servers`: where the key STILL is at this moment. The removals there have only started; on an archived one none can.
     */
    removeEverywhere: build.mutation<{ id: string; servers: KeyServer[] }, string>({
      query: (id) => ({ url: `server-access/${encodeURIComponent(id)}/remove-everywhere/`, method: "POST", body: {} }),
      extraOptions: { silent: true },
      invalidatesTags: ["ServerAccess"],
    }),
  }),
});

/** The list by a read that began after `since` (see keysSince in serverKeysApi.ts). null: it could not be read. */
export const listSince = (since: number) => async (dispatch: AppDispatch): Promise<ServerAccess | null> => {
  for (;;) {
    const read = await dispatch(serverAccessApi.endpoints.getServerAccess.initiate(undefined, { forceRefetch: true, subscribe: false }));
    if ((read.startedTimeStamp ?? since) >= since) return read.isSuccess ? read.data : null;
  }
};

export const { useGetServerAccessQuery, useAddAccessKeyMutation, useRemoveAccessKeyMutation, useRemoveEverywhereMutation } = serverAccessApi;
