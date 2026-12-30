import { configureStore } from "@reduxjs/toolkit";
import { render } from "@testing-library/react";
import type { ReactElement } from "react";
import { Provider } from "react-redux";
import { createMemoryRouter, Outlet, type RouteObject, RouterProvider } from "react-router";

import { routes } from "@/app/router";
import { PreferencesProvider } from "@/i18n";
import { StepUpDialog } from "@/features/auth/StepUpDialog";
import { api, type Me } from "@/lib/api/api";

type Handler = (request: Request, url: URL) => Response | undefined | Promise<Response | undefined>;

/** The Clients list reads the summary and the counts: a test that only serves `/api/clients/` gets them from its rows. */
async function clientsList(request: Request, url: URL, handler: Handler): Promise<Response | undefined> {
  if (url.pathname !== "/api/clients/summary/" && url.pathname !== "/api/clients/counts/") return undefined;
  const list = new URL(url);
  list.pathname = "/api/clients/";
  const answer = await handler(new Request(list, request), list);
  if (!answer?.ok) return answer;
  const body = await answer.json() as { count: number; results: object[] };
  const hidden = { hidden: true };
  return Response.json(url.pathname.endsWith("counts/") ? { all: body.count, uat: 0, live: 0, stopped: 0, archived: 0 }
    : { ...body, results: body.results.map((row) => ({ health: hidden, version_running: hidden, share: hidden, package: hidden, ...row })) });
}

/** The list every money form offers (Settings, Catalogs): a test that needs another one answers `/api/catalogs/currencies/` itself. */
const CURRENCIES = ["EGP", "USD", "EUR", "SAR", "AED", "GBP"].map((name, order) => ({ id: name, name, order, is_active: true, is_default: name === "EGP", version: 1, servers: null }));

/**
 * Renders the real routes at `path` for `me`, with `fetch` stubbed: `/api/me/` answers `me` (a write to it asks `handler` first), `handler` answers the
 * rest (a missing answer is a 404). Returns the router and the fetch mock.
 */
export function renderApp(path: string, me: Me, handler: Handler = () => undefined, pages: RouteObject[] = routes) {
  const fetch = vi.fn(async (request: Request) => {
    const url = new URL(request.url);
    if (url.pathname === "/api/me/") return (request.method === "GET" ? undefined : await handler(request.clone(), url)) ?? Response.json(me);
    return (await handler(request, url)) ?? (await clientsList(request, url, handler)) ?? (request.method === "GET" && url.pathname === "/api/catalogs/currencies/" ? Response.json({ results: CURRENCIES }) : undefined) ?? (/^\/api\/finance\/clients\/[^/]+\/currencies\/$/.test(url.pathname) ? Response.json({ currencies: [] }) : undefined) ?? Response.json({ code: "not_found", message: "Not found.", fields: {} }, { status: 404 });
  });
  vi.stubGlobal("fetch", fetch);
  const store = configureStore({
    reducer: { [api.reducerPath]: api.reducer },
    middleware: (getDefault) => getDefault().concat(api.middleware),
  });
  const router = createMemoryRouter(pages, { initialEntries: [path] });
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

/** Renders one part of a page alone for `me`, with `fetch` answered as renderApp does. */
export function renderPart(part: ReactElement, me: Me, handler?: Handler) {
  return renderApp("/", me, handler, [{ path: "/", element: <Outlet context={me} />, children: [{ index: true, element: part }] }]);
}
