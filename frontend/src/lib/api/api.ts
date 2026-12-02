import { createApi } from "@reduxjs/toolkit/query/react";

import { baseQuery } from "./baseQuery";

/**
 * The signed-in staff user as the server sees them. Permissions come from the server only; the UI uses them to
 * hide what the user cannot do, and the server checks every request again. `GET /api/me/` arrives with accounts
 * (phase 1, PR 2); until then the protected layout always sends the user to the login page.
 */
export type PermissionScope = "all" | "own";

export interface Me {
  id: string;
  email: string;
  name: string;
  permissions: Record<string, PermissionScope>;
}

/** The single API slice; feature endpoints are added with injectEndpoints. */
export const api = createApi({
  reducerPath: "api",
  baseQuery,
  tagTypes: ["Me"],
  endpoints: (build) => ({
    getMe: build.query<Me, void>({
      query: () => "me/",
      providesTags: ["Me"],
      extraOptions: { silent: true },
    }),
  }),
});

export const { useGetMeQuery } = api;
