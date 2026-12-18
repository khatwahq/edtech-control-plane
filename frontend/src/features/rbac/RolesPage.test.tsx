import { configureStore } from "@reduxjs/toolkit";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Provider } from "react-redux";
import { createMemoryRouter, Outlet, RouterProvider } from "react-router";

import { api } from "@/lib/api/api";

import { RolesPage } from "./RolesPage";

function renderRoles() {
  const updates: unknown[] = [];
  const detailReads: string[] = [];
  const role = { id: "owner", name: "Owner", description: "", is_system: true, holders: 1, permissions: [], version: 1 };
  const permission = { key: "users.view", label: "View staff", scopes: ["own", "all"], dangerous: false };
  const manageRoles = { key: "roles.manage", label: "Create, edit and delete roles", scopes: ["all"], dangerous: true };
  const roles = [role, {
    ...role, id: "reader", name: "Reader", is_system: false, holders: 2,
    permissions: [{ key: "roles.manage", scope: "all", added_at: null, effective_at: "2099-01-01T00:00:00Z" }],
  }];
  // as it is now: another administrator granted sessions.revoke after this page loaded
  const reader = roles[1]!;
  const current = { ...reader, version: 2, permissions: [...reader.permissions, { key: "sessions.revoke", scope: "all", added_at: null, effective_at: null }] };
  vi.stubGlobal("fetch", vi.fn(async (request: Request) => {
    const pathname = new URL(request.url).pathname;
    if (request.method === "PATCH") {
      updates.push(await request.json());
      if (updates.length === 1) {
        const stale = { status: 409, code: "stale_version", message: "Changed.", fields: {}, version: 2, current };
        return Response.json(stale, { status: 409 });
      }
      return Response.json({ code: "escalation", message: "scope error", fields: {} }, { status: 403 });
    }
    if (pathname.startsWith("/api/roles/") && pathname !== "/api/roles/") detailReads.push(pathname);
    return Response.json(pathname === "/api/roles/" ? roles : [permission, manageRoles]);
  }));
  const me = { id: "u1", email: "staff@example.test", name: "Staff", permissions: { "roles.manage": "all", "users.view": "own" } };
  const store = configureStore({
    reducer: { [api.reducerPath]: api.reducer },
    middleware: (defaults) => defaults().concat(api.middleware),
  });
  const router = createMemoryRouter([{ element: <Outlet context={me} />, children: [{ index: true, element: <RolesPage /> }] }]);
  render(<Provider store={store}><RouterProvider router={router} /></Provider>);
  return { updates, detailReads };
}

describe("RolesPage", () => {
  it("shows the Owner role as a read-only system role", async () => {
    renderRoles();
    const owner = within(await screen.findByRole("row", { name: /Owner/ }));
    expect(owner.getByText("Owner · read only")).toBeVisible();
    expect(owner.getByText("System")).toBeVisible();
    expect(owner.queryByRole("button", { name: /edit|delete/i })).toBeNull();
  });

  it("uses sentence case for the role list and add form", async () => {
    const user = userEvent.setup();
    renderRoles();
    expect(await screen.findByRole("columnheader", { name: "Role name" })).toBeVisible();
    expect(screen.getByRole("columnheader", { name: "Permissions" })).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Add role" }));
    const dialog = within(screen.getByRole("dialog", { name: "Add role" }));
    expect(dialog.getByRole("textbox", { name: "Role name *" })).toBeVisible();
    expect(dialog.getByRole("button", { name: "Create role" })).toBeVisible();
  });

  it("sends the version it opened; a stale save shows the role as it is now with the person's edit kept", async () => {
    const user = userEvent.setup();
    const { updates, detailReads } = renderRoles();
    const role = within(await screen.findByRole("row", { name: /Reader/ }));
    expect(role.getByText("Waiting")).toBeVisible();
    expect(await role.findByText("Create, edit and delete roles")).toBeVisible();
    expect(role.getByText("roles.manage")).toHaveClass("text-xs");
    expect(role.getByText(/Waiting until/)).toHaveTextContent("Waiting until 1 Jan 2099, 02:00");
    await user.click(role.getByRole("button", { name: "Edit" }));
    const dialog = within(screen.getByRole("dialog", { name: "Edit role: Reader" }));
    expect(dialog.getByRole("heading", { name: "Update permissions" })).toBeVisible();
    const viewStaff = await dialog.findByRole("switch", { name: /View staff/ });
    await user.click(viewStaff);
    await user.click(dialog.getByRole("button", { name: "Update role" }));
    expect(await dialog.findByRole("alert")).toHaveTextContent("Someone else changed this meanwhile. It has been reloaded with your changes kept");
    expect(updates[0]).toEqual({ version: 1, permissions: { "roles.manage": "all", "users.view": "own" } });
    expect(viewStaff).toBeChecked(); // the person's edit is still on screen
    expect(detailReads).toEqual([]); // the 409 carried the current role: no second request
    await user.click(dialog.getByRole("button", { name: "Update role" }));
    expect(await dialog.findByRole("alert")).toHaveTextContent("You can't grant a permission you don't hold at that scope.");
    // saved again on the new version, with the edit replayed on the role as it is now: the grant added meanwhile is kept
    expect(updates[1]).toEqual({ version: 2, permissions: { "roles.manage": "all", "sessions.revoke": "all", "users.view": "own" } });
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
