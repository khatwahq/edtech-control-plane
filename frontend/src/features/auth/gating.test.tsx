import { configureStore } from "@reduxjs/toolkit";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Provider } from "react-redux";
import { createMemoryRouter, MemoryRouter, RouterProvider } from "react-router";

import { routes } from "@/app/router";
import { SidebarContent } from "@/components/layout/Sidebar";
import { api, type Me } from "@/lib/api/api";
import { renderApp } from "@/test/renderApp";

import { hasPermission } from "./permissions";
import { RequirePermission } from "./RequirePermission";

const ME: Me = { id: "u1", email: "op@example.test", name: "Op Erator", permissions: { "servers.view": "own" } };

function renderAt(path: string, status: number, body: unknown) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async (request: Request) => new Response(
      JSON.stringify(new URL(request.url).pathname === "/api/me/" ? body : []),
      { status, headers: { "Content-Type": "application/json" } },
    )),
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
    expect(await screen.findByRole("heading", { name: "Sign in to Khatwa Control" })).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/login");
    expect(new URLSearchParams(router.state.location.search).get("next")).toBe("/servers?page=2");
  });

  it("renders the shell for a signed-in user, from the server's answer", async () => {
    const user = userEvent.setup();
    renderAt("/overview", 200, ME);
    await user.click(await screen.findByRole("button", { name: "User menu: Op Erator" }));
    expect(await screen.findByText("op@example.test")).toBeInTheDocument(); // the menu names the signed-in person
    await user.keyboard("{Escape}");
    expect(screen.getByRole("navigation", { name: "Main" })).toBeInTheDocument();
    expect(await screen.findByRole("heading", { name: "Welcome, Op Erator" })).toBeInTheDocument();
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

  it.each([
    ["/staff", "Staff"],
    ["/roles", "Roles"],
  ])("hides the Settings link and denies direct access to %s without a read permission", async (path, label) => {
    renderAt(path, 200, ME);
    expect(await screen.findByText("You don't have access to this page")).toBeVisible();
    expect(screen.queryByRole("link", { name: label })).toBeNull();
    expect(screen.queryByRole("link", { name: "Settings" })).toBeNull();
  });

  it("says in Arabic that the page is not theirs to open, with the way back", async () => {
    renderApp("/staff", { ...ME, language: "ar" });
    expect(await screen.findByRole("heading", { name: "مالكش صلاحية تفتح الصفحة دي", level: 1 })).toBeVisible();
    expect(screen.getByRole("link", { name: "ارجع لصفحة اليوم" })).toHaveAttribute("href", "/");
  });

  it.each([
    ["/staff", "Staff", "users.view", "Settings", "Team and roles"],
    ["/staff", "Staff", "users.manage", "Settings", "Team and roles"],
    ["/roles", "Roles", "users.view", "Roles", "Team and roles"],
    ["/roles", "Roles", "users.manage", "Roles", "Team and roles"],
    ["/roles", "Team and roles", "roles.manage", "Roles", "Settings"],
  ])("opens %s and shows its %s link with %s", async (path, label, permission, title, menu) => {
    renderAt(path, 200, { ...ME, permissions: { [permission]: "all" } });
    expect(await screen.findByRole("heading", { level: 1, name: title })).toBeVisible();
    // Roles and Staff are Settings pages: Settings in the sidebar leads to them, and the Settings menu lists them
    expect(within(screen.getByRole("navigation", { name: menu })).getByRole("link", { name: label })).toHaveAttribute("href", path);
    expect(within(screen.getByRole("navigation", { name: "Main" })).getByRole("link", { name: "Settings" })).toHaveAttribute("href", "/roles");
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
      { wrapper: MemoryRouter },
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

  it("the sidebar lists only permitted entries, by group, and hides a group with nothing to open", () => {
    const store = configureStore({ reducer: { [api.reducerPath]: api.reducer }, middleware: (getDefault) => getDefault().concat(api.middleware) });
    const router = createMemoryRouter([{ path: "*", element: <Provider store={store}><SidebarContent me={ME} onSearch={() => undefined} /></Provider> }]);
    render(<RouterProvider router={router} />);
    expect(screen.getByText("Today")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Fleet" })).toBeInTheDocument();
    expect(screen.getByText("Servers")).toBeInTheDocument();
    expect(screen.queryByText("Audit log")).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Workspace" })).toBeNull();
    expect(screen.queryByText("Inbox")).toBeNull();
  });
});
