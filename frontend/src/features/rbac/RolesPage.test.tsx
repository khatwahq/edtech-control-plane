import { configureStore } from "@reduxjs/toolkit";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Provider } from "react-redux";
import { createMemoryRouter, Outlet, RouterProvider } from "react-router";

import { api } from "@/lib/api/api";

import { RolesPage } from "./RolesPage";

function renderRoles({ freshReads = Infinity } = {}) {
  const updates: unknown[] = [];
  let reads = 0; // reads of the role's detail; after `freshReads` of them the server fails
  const role = { id: "owner", name: "Owner", description: "", is_system: true, holders: 1, permissions: [] };
  const permission = { key: "users.view", label: "View staff", scopes: ["own", "all"], dangerous: false };
  const roles = [role, {
    ...role, id: "reader", name: "Reader", is_system: false, holders: 2,
    permissions: [{ key: "roles.manage", scope: "all", added_at: null, effective_at: "2099-01-01T00:00:00Z" }],
  }];
  vi.stubGlobal("fetch", vi.fn(async (request: Request) => {
    if (request.method === "PATCH") {
      updates.push(await request.json());
      return Response.json({ code: "escalation", message: "scope error", fields: {} }, { status: 403 });
    }
    const pathname = new URL(request.url).pathname;
    if (pathname === "/api/roles/reader/" && ++reads > freshReads) {
      return Response.json({ code: "server_error", message: "Down.", fields: {} }, { status: 503 });
    }
    if (pathname === "/api/roles/reader/") {
      // as it is now: another administrator granted sessions.revoke after this page loaded
      const reader = roles[1]!;
      return Response.json({ ...reader, permissions: [...reader.permissions, { key: "sessions.revoke", scope: "all", added_at: null, effective_at: null }] });
    }
    return Response.json(pathname === "/api/roles/" ? roles : [permission]);
  }));
  const me = { id: "u1", email: "staff@example.test", name: "Staff", permissions: { "roles.manage": "all", "users.view": "own" } };
  const store = configureStore({
    reducer: { [api.reducerPath]: api.reducer },
    middleware: (defaults) => defaults().concat(api.middleware),
  });
  const router = createMemoryRouter([{ element: <Outlet context={me} />, children: [{ index: true, element: <RolesPage /> }] }]);
  render(<Provider store={store}><RouterProvider router={router} /></Provider>);
  return updates;
}

describe("RolesPage", () => {
  it("shows the Owner role as a read-only system role", async () => {
    renderRoles();
    const owner = within(await screen.findByRole("row", { name: /Owner/ }));
    expect(owner.getByText("Owner · read only")).toBeVisible();
    expect(owner.getByText("System")).toBeVisible();
    expect(owner.queryByRole("button", { name: /edit|delete/i })).toBeNull();
  });

  it("keeps existing grants in a scope update and displays a rejected change in the editor", async () => {
    const user = userEvent.setup();
    const updates = renderRoles();
    const role = within(await screen.findByRole("row", { name: /Reader/ }));
    expect(role.getByText("Waiting")).toBeVisible();
    expect(role.getByText(/Waiting until/)).toHaveTextContent(new Date("2099-01-01T00:00:00Z").toLocaleString());
    await user.click(role.getByRole("button", { name: "Edit" }));
    const dialog = within(screen.getByRole("dialog", { name: "Edit role Reader" }));
    await user.click(await dialog.findByRole("checkbox", { name: /View staff/ }));
    await user.click(dialog.getByRole("button", { name: "Save changes" }));
    expect(await dialog.findByRole("alert")).toHaveTextContent("You can't grant a permission you don't hold at that scope.");
    expect(updates).toHaveLength(1);
    // this edit replayed on the role as it is now: the grant added meanwhile is kept, nothing else is restored
    expect(updates[0]).toEqual({ permissions: { "roles.manage": "all", "sessions.revoke": "all", "users.view": "own" } });
  });

  it("sends no permission map when the fresh read fails, even with an older copy cached", async () => {
    const user = userEvent.setup();
    const updates = renderRoles({ freshReads: 1 });
    const role = within(await screen.findByRole("row", { name: /Reader/ }));
    await user.click(role.getByRole("button", { name: "Edit" }));
    const dialog = within(screen.getByRole("dialog", { name: "Edit role Reader" }));
    await user.click(await dialog.findByRole("checkbox", { name: /View staff/ }));
    await user.click(dialog.getByRole("button", { name: "Save changes" }));
    await dialog.findByRole("alert"); // first save: read succeeded, the server refused the change
    await user.click(dialog.getByRole("button", { name: "Save changes" }));
    await waitFor(() => expect(dialog.getByRole("alert")).toHaveTextContent("Down."));
    expect(updates).toHaveLength(1);
  });

  it("explains why a role with holders cannot be deleted", async () => {
    const user = userEvent.setup();
    renderRoles();
    const role = within(await screen.findByRole("row", { name: /Reader/ }));
    await user.click(role.getByRole("button", { name: /delete/i }));
    const dialog = within(screen.getByRole("alertdialog", { name: "Delete role Reader?" }));
    expect(dialog.getByText(/Take this role from its 2 holders first/)).toBeVisible();
    expect(dialog.getByRole("button", { name: /delete/i })).toBeDisabled();
  });
});
