import { configureStore } from "@reduxjs/toolkit";
import { render, screen } from "@testing-library/react";
import { Provider } from "react-redux";
import { createMemoryRouter, RouterProvider } from "react-router";

import { routes } from "@/app/router";
import { Sidebar } from "@/components/layout/Sidebar";
import { api, type Me } from "@/lib/api/api";

import { hasPermission } from "./permissions";
import { RequirePermission } from "./RequirePermission";

const ME: Me = { id: "u1", email: "op@example.test", name: "Op Erator", permissions: { "servers.view": "own" } };

function renderAt(path: string, status: number, body: unknown) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } })),
  );
  const store = configureStore({
    reducer: { [api.reducerPath]: api.reducer },
    middleware: (getDefault) => getDefault().concat(api.middleware),
  });
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  render(
    <Provider store={store}>
      <RouterProvider router={router} />
    </Provider>,
  );
  return router;
}

describe("protected layout", () => {
  it("sends an unknown session to login with a safe next", async () => {
    const router = renderAt("/servers?page=2", 401, { status: 401, code: "not_authenticated", message: "", fields: {} });
    expect(await screen.findByRole("heading", { name: "Sign in" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/login");
    expect(screen.getByTestId("next-path")).toHaveTextContent("/servers?page=2");
  });

  it("renders the shell for a signed-in user, from the server's answer", async () => {
    renderAt("/", 200, ME);
    expect(await screen.findByText("Op Erator")).toBeInTheDocument();
    expect(screen.getByRole("navigation", { name: "Main" })).toBeInTheDocument();
    expect(screen.getByText("Nothing here yet")).toBeInTheDocument();
  });

  it("shows an error state, not the login page, when the server fails", async () => {
    const router = renderAt("/servers", 500, "<html>boom</html>");
    expect(await screen.findByText("The control plane is not answering")).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/servers");
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });

  it("shows an error state, not the login page, on a network error", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => Promise.reject(new TypeError("offline"))));
    const store = configureStore({
      reducer: { [api.reducerPath]: api.reducer },
      middleware: (getDefault) => getDefault().concat(api.middleware),
    });
    const router = createMemoryRouter(routes, { initialEntries: ["/servers"] });
    render(
      <Provider store={store}>
        <RouterProvider router={router} />
      </Provider>,
    );
    expect(await screen.findByText("The control plane is not answering")).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/servers");
  });

  it("shows not found inside the shell", async () => {
    renderAt("/nowhere", 200, ME);
    expect(await screen.findByText("Page not found")).toBeInTheDocument();
  });
});

describe("permissions", () => {
  it("compares scopes: all covers own, own does not cover all", () => {
    const me: Me = { ...ME, permissions: { a: "all", b: "own" } };
    expect(hasPermission(me, "a", "all")).toBe(true);
    expect(hasPermission(me, "a", "own")).toBe(true);
    expect(hasPermission(me, "b", "own")).toBe(true);
    expect(hasPermission(me, "b", "all")).toBe(false);
    expect(hasPermission(me, "c")).toBe(false);
    expect(hasPermission(undefined, "a")).toBe(false);
  });

  it("ignores inherited keys such as constructor and __proto__", () => {
    expect(hasPermission(ME, "constructor")).toBe(false);
    expect(hasPermission(ME, "__proto__")).toBe(false);
    expect(hasPermission(ME, "toString", "all")).toBe(false);
    expect(hasPermission(ME, "hasOwnProperty")).toBe(false);
  });

  it("RequirePermission hides content the server did not grant", () => {
    const { rerender } = render(
      <RequirePermission me={ME} permission="audit.view">
        secret page
      </RequirePermission>,
    );
    expect(screen.queryByText("secret page")).not.toBeInTheDocument();
    expect(screen.getByText("You don't have access to this page")).toBeInTheDocument();
    rerender(
      <RequirePermission me={ME} permission="servers.view">
        servers page
      </RequirePermission>,
    );
    expect(screen.getByText("servers page")).toBeInTheDocument();
  });

  it("the sidebar lists only permitted entries", async () => {
    const { LayoutDashboard } = await import("lucide-react");
    const items = [
      { label: "Overview", to: "/", icon: LayoutDashboard },
      { label: "Servers", to: "/servers", icon: LayoutDashboard, permission: "servers.view" },
      { label: "Audit", to: "/audit", icon: LayoutDashboard, permission: "audit.view" },
    ];
    const router = createMemoryRouter([{ path: "*", element: <Sidebar me={ME} items={items} /> }]);
    render(<RouterProvider router={router} />);
    expect(screen.getByText("Overview")).toBeInTheDocument();
    expect(screen.getByText("Servers")).toBeInTheDocument();
    expect(screen.queryByText("Audit")).not.toBeInTheDocument();
  });
});
