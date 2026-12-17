import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import type { Me } from "@/lib/api/api";
import { renderApp } from "@/test/renderApp";

const me: Me = { id: "u1", email: "ann@example.test", name: "Ann", permissions: {} };
const sessions = [
  { id: "s-current", created_at: "2026-12-03T09:00:00Z", last_seen_at: "2026-12-03T10:00:00Z", ip: "203.0.113.1", current: true },
  { id: "s-other", created_at: "2026-12-02T09:00:00Z", last_seen_at: "2026-12-02T10:00:00Z", ip: "198.51.100.7", current: false },
];
const CODES = ["aaaa-bbbb-cccc", "dddd-eeee-ffff"];

function accountServer() {
  let regenerations = 0;
  return (_request: Request, url: URL) => {
    if (url.pathname === "/api/auth/sessions/") return Response.json(sessions);
    if (url.pathname === "/api/auth/sessions/s-other/revoke/") return new Response(null, { status: 204 });
    if (url.pathname === "/api/auth/step-up/") return new Response(null, { status: 204 });
    if (url.pathname === "/api/auth/recovery-codes/") {
      return regenerations++ === 0
        ? Response.json({ code: "step_up_required", message: "", purpose: "recovery_codes.regenerate" }, { status: 403 })
        : Response.json({ recovery_codes: CODES });
    }
    return undefined;
  };
}

describe("Account page", () => {
  it("lists the effective permissions (moved here from Overview), sorted, ignoring unknown scopes", async () => {
    renderApp("/account", {
      ...me,
      permissions: { "users.view": "own", "audit.view": "all", "roles.manage": "everything" } as unknown as Me["permissions"],
    }, accountServer());
    const permissions = within(await screen.findByRole("list", { name: "Effective permissions" }));
    expect(permissions.getAllByRole("listitem").map((item) => item.textContent)).toEqual(["audit.viewall", "users.viewown"]);
  });

  it("says so when the user has no permission yet", async () => {
    renderApp("/account", me, accountServer());
    expect(await screen.findByText("You have no permissions yet. Ask an Owner for a role.")).toBeVisible();
    expect(screen.queryByRole("list", { name: "Effective permissions" })).toBeNull();
  });

  it("shows only what the API supports: profile, sessions, recovery codes, step-up test", async () => {
    renderApp("/account", me, accountServer());
    expect(await screen.findByRole("heading", { name: "My account and security" })).toBeVisible();
    expect(screen.getByText("ann@example.test", { selector: "dd" })).toBeInTheDocument();
    for (const missing of [/change (my )?password/i, /edit profile/i, /change email/i, /sign out all/i]) {
      expect(screen.queryByRole("button", { name: missing })).toBeNull();
    }
    expect(screen.queryByLabelText(/password/i)).toBeNull();
    const list = await screen.findByRole("list", { name: "Signed-in sessions" });
    expect(within(list).getAllByRole("button", { name: "Sign out" })).toHaveLength(1); // not the current session
    expect(within(list).getByText(/Signed in 3 Dec 2026, 11:00 · last seen 3 Dec 2026, 12:00/)).toBeInTheDocument(); // Cairo time
  });

  it("signs out another session", async () => {
    const { fetch } = renderApp("/account", me, accountServer());
    const user = userEvent.setup();
    const list = await screen.findByRole("list", { name: "Signed-in sessions" });
    await user.click(within(list).getByRole("button", { name: "Sign out" }));
    await waitFor(() => expect(fetch.mock.calls.some(([request]) => new URL((request as Request).url).pathname === "/api/auth/sessions/s-other/revoke/")).toBe(true));
  });

  it("the old address goes to the account page", async () => {
    const { router } = renderApp("/account/security", me, accountServer());
    expect(await screen.findByRole("heading", { name: "My account and security" })).toBeVisible();
    expect(router.state.location.pathname).toBe("/account");
  });

  it("replaces recovery codes after the step-up, shows them once and keeps them nowhere in the browser", async () => {
    const stores = [vi.spyOn(Storage.prototype, "setItem")]; // both kinds of web storage
    const cookieBefore = document.cookie;
    const log = [vi.spyOn(console, "log"), vi.spyOn(console, "info"), vi.spyOn(console, "warn"), vi.spyOn(console, "error")];
    const { store } = renderApp("/account", me, accountServer());
    const user = userEvent.setup();
    await user.click(await screen.findByRole("button", { name: "Replace my recovery codes" }));
    const stepUp = await screen.findByRole("dialog", { name: "Confirm it is you" });
    await user.type(within(stepUp).getByLabelText("Authenticator code"), "123456");
    await user.click(within(stepUp).getByRole("button", { name: "Confirm" }));
    const shown = await screen.findByRole("list", { name: "Recovery codes" });
    await waitFor(() => expect(JSON.stringify(store.getState())).not.toContain(CODES[0]));
    expect(within(shown).getAllByRole("listitem").map((item) => item.textContent)).toEqual(CODES);

    expect(stores[0]).not.toHaveBeenCalled();
    expect(document.cookie).toBe(cookieBefore);
    for (const spy of log) expect(JSON.stringify(spy.mock.calls)).not.toContain(CODES[0]);
    expect(window.location.href).not.toContain(CODES[0]);

    await user.click(screen.getByRole("checkbox", { name: "I have stored my recovery codes" }));
    await user.click(screen.getByRole("button", { name: "Continue" }));
    expect(screen.queryByText(CODES[0]!)).toBeNull();
    expect(screen.getByRole("button", { name: "Replace my recovery codes" })).toBeVisible();
    // Nothing else keeps them: the API cache dropped the answer as soon as the page copied it.
    expect(JSON.stringify(store.getState())).not.toContain(CODES[0]);
  });

  it("holds the follow-up sound switch for a CRM reader (ON by default, saved on the server) and not for anyone else", async () => {
    const user = userEvent.setup();
    const saved: unknown[] = [];
    renderApp("/account", { ...me, permissions: { "crm.view": "own" } }, async (request, url) => {
      if (url.pathname === "/api/crm/preferences/" && request.method === "GET") return Response.json({ play_sound: true });
      if (url.pathname === "/api/crm/preferences/" && request.method === "PUT") { saved.push(await request.json()); return Response.json({ play_sound: false }); }
      return accountServer()(request, url);
    });
    const sound = await screen.findByRole("switch", { name: "Play a sound for due follow-ups" });
    await waitFor(() => expect(sound).toBeChecked());
    await user.click(sound);
    await waitFor(() => expect(saved).toEqual([{ play_sound: false }]));
  });

  it("has no sound switch without a CRM reader permission", async () => {
    renderApp("/account", me, accountServer());
    await screen.findByRole("heading", { name: "My account and security" });
    expect(screen.queryByRole("switch")).toBeNull();
  });
});
