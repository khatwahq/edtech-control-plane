import { configureStore } from "@reduxjs/toolkit";

import { api } from "@/lib/api/api";

/** In-memory only: nothing is persisted to browser storage. */
export function makeStore() {
  return configureStore({
    reducer: { [api.reducerPath]: api.reducer },
    middleware: (getDefault) => getDefault().concat(api.middleware),
    // Actions carry mutation arguments (passwords, link tokens, authenticator codes) and query answers (client
    // contacts): never hand them to a browser extension, in any build, development included.
    devTools: false,
  });
}

export const store = makeStore();
export type AppStore = ReturnType<typeof makeStore>;
export type RootState = ReturnType<AppStore["getState"]>;
export type AppDispatch = AppStore["dispatch"];
