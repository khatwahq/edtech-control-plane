import { api } from "@/lib/api/api";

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
  /** The servers it was put on. A removed key stays there until someone deletes it by hand: the panel cannot do it yet. */
  servers: { id: string; label: string }[];
}

export interface ServerAccess {
  keys: AccessKey[];
  /** Taken off the list, and still on a server. */
  removed: AccessKey[];
}

const serverAccessApi = api.enhanceEndpoints({ addTagTypes: ["ServerAccess"] }).injectEndpoints({
  endpoints: (build) => ({
    getServerAccess: build.query<ServerAccess, void>({ query: () => "server-access/", providesTags: ["ServerAccess"] }),
    addAccessKey: build.mutation<AccessKey, { name: string; public_key: string }>({
      query: (body) => ({ url: "server-access/", method: "POST", body }),
      extraOptions: { silent: true },
      invalidatesTags: (_result, error) => (error ? [] : ["ServerAccess"]),
    }),
    removeAccessKey: build.mutation<AccessKey, string>({
      query: (id) => ({ url: `server-access/${encodeURIComponent(id)}/remove/`, method: "POST", body: {} }),
      extraOptions: { silent: true },
      invalidatesTags: ["ServerAccess"], // someone else may have removed it already
    }),
  }),
});

export const { useGetServerAccessQuery, useAddAccessKeyMutation, useRemoveAccessKeyMutation } = serverAccessApi;
