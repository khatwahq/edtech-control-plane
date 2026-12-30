import { act, cleanup, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { meWith } from "@/test/api";
import { renderApp } from "@/test/renderApp";

const OWNER = { id: "owner", name: "Owner", description: "", is_system: true, holders: 1, permissions: [], version: 1 };
const grant = (key: string, effective_at: string | null = null) => ({ key, scope: "all", added_at: null, effective_at });
const READER = { ...OWNER, id: "reader", name: "Reader", description: "Reads.", is_system: false, holders: 2, permissions: [grant("roles.manage", "2099-01-01T00:00:00Z")] };
const EMPTY = { ...OWNER, id: "empty", name: "Empty", is_system: false, holders: 0 };
const CATALOG = [
  { key: "users.view", label: "x", scopes: ["all"], dangerous: false },
  { key: "roles.manage", label: "x", scopes: ["all"], dangerous: true },
  { key: "sessions.revoke_any", label: "x", scopes: ["all"], dangerous: true },
];

function serve(answer: (request: Request, body: unknown) => Response | undefined = () => undefined) {
  const sent: { method: string; path: string; body: unknown }[] = [];
  const handler = async (request: Request, url: URL) => {
    if (request.method !== "GET" && url.pathname.startsWith("/api/roles/")) {
      const body = request.method === "DELETE" ? null : await request.json() as unknown;
      sent.push({ method: request.method, path: url.pathname, body });
      return answer(request, body);
    }
    if (url.pathname === "/api/roles/") return Response.json([OWNER, READER, EMPTY]);
    if (url.pathname === "/api/permissions/") return Response.json(CATALOG);
    return undefined;
  };
  return { sent, handler };
}
const MANAGER = meWith("roles.manage", "users.view");
const form = (name: string) => screen.findByRole("form", { name });
const pick = (name: RegExp) => within(screen.getByRole("region", { name: "Roles" })).getByRole("button", { name });

describe("RolesPage", () => {
  it("opens the first role that can be edited; the Owner role is read only", async () => {
    const user = userEvent.setup();
    renderApp("/roles", MANAGER, serve().handler);
    expect(within(await form("Reader")).getByText("Custom role")).toBeVisible();
    await user.click(pick(/^Owner/));
    const owner = within(await form("Owner"));
    expect(owner.getByText("System role · read only")).toBeVisible();
    expect(owner.queryByRole("button")).toBeNull();
    for (const one of owner.getAllByRole("switch")) expect(one).toBeDisabled();
  });

  it.each([["en", "2 people have it", "1 permission"], ["ar", "مع شخصين", "صلاحية واحدة"]] as const)("in %s, each role's two numbers say what they count", async (language, holders, permissions) => {
    renderApp("/roles", { ...MANAGER, language }, serve().handler);
    const row = within(await screen.findByRole("button", { name: /^Reader/ }));
    for (const words of [holders, permissions]) {
      expect(row.getByText(words)).not.toHaveClass("sr-only");
      expect(row.getByText(words).closest("[aria-hidden]")).toBeNull();
    }
  });

  it("sends the version it opened; a stale save shows the role as it is now with the person's edit kept", async () => {
    const user = userEvent.setup();
    const current = { ...READER, version: 2, permissions: [...READER.permissions, grant("sessions.revoke_any")] };
    let first = true;
    const { sent, handler } = serve(() => {
      if (!first) return Response.json({ code: "escalation", message: "x", fields: {} }, { status: 403 });
      first = false;
      return Response.json({ status: 409, code: "stale_version", message: "Changed.", fields: {}, version: 2, current }, { status: 409 });
    });
    renderApp("/roles?role=reader", meWith("roles.manage", "users.view", "sessions.revoke_any"), handler);
    const editor = within(await form("Reader"));
    expect(editor.getByText(/^Starts/)).toHaveTextContent("Starts 1 Jan 2099, 02:00");
    const save = editor.getByRole("button", { name: "Save role" });
    expect(save).toBeDisabled();
    await user.click(editor.getByRole("switch", { name: "See the team and their roles" }));
    await user.click(save);
    expect(await editor.findByRole("alert")).toHaveTextContent("Someone else changed this meanwhile.");
    expect(sent[0]!.body).toEqual({ version: 1, permissions: { "roles.manage": "all", "users.view": "all" } });
    expect(editor.getByRole("switch", { name: "See the team and their roles" })).toBeChecked();
    expect(editor.getByRole("switch", { name: "Sign someone else out" })).toBeChecked();
    await user.click(save);
    await waitFor(() => expect(editor.getByRole("alert")).toHaveTextContent("You can't grant a permission you don't hold at that scope."));
    expect(sent[1]!.body).toEqual({ version: 2, permissions: { "roles.manage": "all", "users.view": "all", "sessions.revoke_any": "all" } });
  });

  it("becomes read only, as it is now, when a colleague's save gave the role more than this person holds", async () => {
    const user = userEvent.setup();
    const current = { ...READER, version: 2, permissions: [...READER.permissions, grant("sessions.revoke_any")] };
    renderApp("/roles?role=reader", MANAGER, serve(() => Response.json({ status: 409, code: "stale_version", message: "Changed.", fields: {}, version: 2, current }, { status: 409 })).handler);
    const editor = within(await form("Reader"));
    await user.click(editor.getByRole("switch", { name: "See the team and their roles" }));
    await user.click(editor.getByRole("button", { name: "Save role" }));
    expect(await editor.findByText(/^This role has permissions you do not hold/)).toBeVisible();
    expect(editor.getByRole("switch", { name: "Sign someone else out" })).toBeChecked();
    expect(editor.getByRole("switch", { name: "See the team and their roles" })).not.toBeChecked(); // never saved
    expect(editor.queryByRole("alert")).toBeNull();
  });

  it("reads the roles again when the server says the role is beyond this person, and turns read only", async () => {
    const user = userEvent.setup();
    let widened = false;
    const { handler } = serve(() => { widened = true; return Response.json({ code: "escalation", message: "x", fields: {} }, { status: 403 }); });
    renderApp("/roles?role=reader", MANAGER, (request, url) => widened && request.method === "GET" && url.pathname === "/api/roles/"
      ? Response.json([OWNER, { ...READER, version: 2, permissions: [...READER.permissions, grant("sessions.revoke_any")] }, EMPTY]) : handler(request, url));
    const editor = within(await form("Reader"));
    await user.click(editor.getByRole("switch", { name: "See the team and their roles" }));
    await user.click(editor.getByRole("button", { name: "Save role" }));
    expect(await editor.findByText(/^This role has permissions you do not hold/)).toBeVisible();
    expect(editor.getByRole("switch", { name: "Sign someone else out" })).toBeChecked();
    expect(editor.getByRole("switch", { name: "See the team and their roles" })).not.toBeChecked();
  });

  it("creates a role from its name and permissions, says what a sensitive one means, and stays on it", async () => {
    const user = userEvent.setup();
    const { sent, handler } = serve((_request, body) => Response.json({ ...EMPTY, ...(body as object), id: "made", permissions: [grant("roles.manage")] }, { status: 201 }));
    renderApp("/roles", MANAGER, handler);
    await form("Reader");
    await user.click(screen.getByRole("button", { name: "Add role" }));
    const editor = within(await form("New role"));
    await user.click(editor.getByRole("switch", { name: "Create, edit and delete roles" }));
    expect(editor.getByRole("status")).toHaveTextContent("needs a new code from you");
    expect(editor.getByRole("button", { name: "Save role" })).toBeDisabled(); // no name yet
    await user.type(editor.getByLabelText("Role name"), " Helper ");
    await user.click(editor.getByRole("button", { name: "Save role" }));
    await waitFor(() => expect(screen.getByRole("form", { name: "Helper" })).toBeVisible());
    expect(sent).toEqual([{ method: "POST", path: "/api/roles/", body: { name: "Helper", description: "", permissions: { "roles.manage": "all" } } }]);
  });

  it("asks before unsaved changes are lost", async () => {
    const user = userEvent.setup();
    renderApp("/roles?role=reader", MANAGER, serve().handler);
    const editor = within(await form("Reader"));
    await user.click(editor.getByRole("switch", { name: "See the team and their roles" }));
    await user.click(pick(/^Empty/));
    await user.click(within(await screen.findByRole("alertdialog", { name: "Leave without saving?" })).getByRole("button", { name: "Keep editing" }));
    expect(editor.getByRole("switch", { name: "See the team and their roles" })).toBeChecked();
    await user.click(pick(/^Empty/));
    await user.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Leave without saving" }));
    expect(within(await form("Empty")).getByRole("switch", { name: "See the team and their roles" })).not.toBeChecked();
  });

  it("asks too when a link or the browser's Back leaves the page", async () => {
    const user = userEvent.setup();
    const { router } = renderApp("/account", MANAGER, serve().handler);
    await screen.findByRole("navigation", { name: "Main" });
    await act(() => router.navigate("/roles?role=reader"));
    const seen = () => screen.getByRole("switch", { name: "See the team and their roles" });
    await user.click(within(await form("Reader")).getByRole("switch", { name: "See the team and their roles" }));
    await act(() => router.navigate(-1));
    await user.click(within(await screen.findByRole("alertdialog", { name: "Leave without saving?" })).getByRole("button", { name: "Keep editing" }));
    expect(router.state.location.pathname).toBe("/roles");
    expect(seen()).toBeChecked();
    await user.click(within(screen.getByRole("navigation", { name: "Settings" })).getByRole("link", { name: "Security" }));
    await user.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Leave without saving" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/account"));
  });

  it("is read only, and says why, when the role holds more than this person does", async () => {
    renderApp("/roles?role=reader", { ...MANAGER, permissions: { "roles.manage": "own", "users.view": "all" } } as typeof MANAGER, serve().handler);
    const editor = within(await form("Reader"));
    expect(editor.getByText("This role has permissions you do not hold, so someone who holds them has to change it.")).toBeVisible();
    expect(editor.queryByRole("button")).toBeNull();
    for (const one of editor.getAllByRole("switch")) expect(one).toBeDisabled();
  });

  it("says in our words that someone was given the role while its delete window was open", async () => {
    const user = userEvent.setup();
    renderApp("/roles?role=empty", MANAGER, serve(() => Response.json({ code: "role_in_use", message: "1 user(s) hold this role: take it from them first.", fields: {} }, { status: 409 })).handler);
    await user.click(within(await form("Empty")).getByRole("button", { name: "Actions Empty" }));
    await user.click(await screen.findByRole("menuitem", { name: "Delete role" }));
    const dialog = within(await screen.findByRole("alertdialog"));
    await user.click(dialog.getByRole("button", { name: "Delete role" }));
    expect(await dialog.findByText("Some people still hold this role. Take it from them in Team first.")).toBeVisible();
    expect(dialog.queryByText(/user\(s\)|No one holds/)).toBeNull();
    expect(dialog.getByRole("button", { name: "Delete role" })).toBeDisabled();
  });

  it("deletes a role no one holds, and says why another cannot be deleted", async () => {
    const user = userEvent.setup();
    const { sent, handler } = serve(() => new Response(null, { status: 204 }));
    renderApp("/roles?role=reader", MANAGER, handler);
    const open = async (name: string) => {
      await user.click(within(await form(name)).getByRole("button", { name: `Actions ${name}` }));
      await user.click(await screen.findByRole("menuitem", { name: "Delete role" }));
      return within(await screen.findByRole("alertdialog", { name: `Delete role ${name}?` }));
    };
    const held = await open("Reader");
    expect(held.getByText(/Some people still hold this role/)).toBeVisible();
    expect(held.getByRole("button", { name: "Delete role" })).toBeDisabled();
    await user.click(held.getByRole("button", { name: "Go back" }));
    await user.click(pick(/^Empty/));
    await user.click((await open("Empty")).getByRole("button", { name: "Delete role" }));
    await waitFor(() => expect(sent).toEqual([{ method: "DELETE", path: "/api/roles/empty/", body: null }]));
    expect(await form("Reader")).toBeVisible();
  });

  it("is read only for someone who may only see the roles, and for a role you hold", async () => {
    renderApp("/roles?role=reader", meWith("users.view"), serve().handler);
    expect(within(await form("Reader")).queryByRole("button")).toBeNull();
    expect(screen.queryByRole("button", { name: "Add role" })).toBeNull();
    cleanup();
    renderApp("/roles?role=reader", { ...MANAGER, roles: [{ id: "reader", name: "Reader" }] }, serve().handler);
    expect(await screen.findByText("You hold this role, so someone else has to change it.")).toBeVisible();
    expect(within(await form("Reader")).queryByRole("button", { name: "Save role" })).toBeNull();
  });
});
