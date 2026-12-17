import { configureStore } from "@reduxjs/toolkit";
import { render } from "@testing-library/react";
import { Provider } from "react-redux";
import { createMemoryRouter, RouterProvider } from "react-router";

import { routes } from "@/app/router";
import { PreferencesProvider } from "@/i18n";
import { StepUpDialog } from "@/features/auth/StepUpDialog";
import { api, type Me } from "@/lib/api/api";

type Handler = (request: Request, url: URL) => Response | undefined | Promise<Response | undefined>;

/**
 * Renders the real routes at `path` for `me`, with `fetch` stubbed: `/api/me/` answers `me`, `handler` answers the
 * rest (a missing answer is a 404). Returns the router and the fetch mock.
 */
export function renderApp(path: string, me: Me, handler: Handler = () => undefined) {
  const fetch = vi.fn(async (request: Request) => {
    const url = new URL(request.url);
    if (url.pathname === "/api/me/") return Response.json(me);
    return (await handler(request, url)) ?? Response.json({ code: "not_found", message: "Not found.", fields: {} }, { status: 404 });
  });
  vi.stubGlobal("fetch", fetch);
  const store = configureStore({
    reducer: { [api.reducerPath]: api.reducer },
    middleware: (getDefault) => getDefault().concat(api.middleware),
  });
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  render(
    <Provider store={store}>
      <PreferencesProvider>
        <RouterProvider router={router} />
        <StepUpDialog />
      </PreferencesProvider>
    </Provider>,
  );
  return { router, fetch, store };
}
