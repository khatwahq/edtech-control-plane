import { api, type Me } from "@/lib/api/api";

export interface PreferencesPatch {
  language?: "ar" | "en" | null;
  theme?: "light" | "dark" | null;
  sidebar?: "open" | "closed" | null;
}

export const preferencesApi = api.injectEndpoints({
  endpoints: (build) => ({
    /** The user's own language, theme and sidebar (PATCH /api/me/); null = follow the browser or the system. Nobody else's row. */
    updatePreferences: build.mutation<Me, PreferencesPatch>({
      query: (body) => ({ url: "me/", method: "PATCH", body }),
      async onQueryStarted(patch, { dispatch, queryFulfilled }) {
        // the signed-in user is in the cache: it shows the new choice at once, and goes back if the server refuses
        const undo = dispatch(api.util.updateQueryData("getMe", undefined, (draft) => { Object.assign(draft, patch); }));
        try {
          await queryFulfilled;
        } catch {
          undo.undo();
        }
      },
    }),
  }),
});

export const { useUpdatePreferencesMutation } = preferencesApi;
