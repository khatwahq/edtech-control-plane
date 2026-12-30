import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import type { Device } from "@/features/auth/authApi";
import type { Me } from "@/lib/api/api";
import { apiError, requestsOf } from "@/test/api";
import { renderApp } from "@/test/renderApp";

const me: Me = { id: "u1", email: "ann@example.test", name: "Ann", permissions: {} };
const sessions = [
  { id: "s-current", created_at: "2026-12-03T09:00:00Z", last_seen_at: "2026-12-03T10:00:00Z", ip: "203.0.113.1", current: true, trusted_device: false },
  { id: "s-other", created_at: "2026-12-02T09:00:00Z", last_seen_at: "2026-12-02T10:00:00Z", ip: "198.51.100.7", current: false, trusted_device: true },
];
const CODES = ["aaaa-bbbb-cccc", "dddd-eeee-ffff"];

const trustedDevices: Device[] = [
  { id: "d-current", label: "Firefox on Mac", created_at: "2026-12-03T09:00:00Z", last_used_at: "2026-12-03T10:00:00Z",
    expires_at: "2027-01-02T09:00:00Z", current: true },
  { id: "d-other", label: "Chrome on Android", created_at: "2026-12-02T09:00:00Z", last_used_at: "2026-12-02T10:00:00Z",
    expires_at: "2027-01-01T09:00:00Z", current: false },
];

function accountServer(initialDevices: Device[] = []) {
  let regenerations = 0;
  let devices = initialDevices;
  return (request: Request, url: URL) => {
    if (url.pathname === "/api/auth/sessions/") return Response.json(sessions);
    if (url.pathname === "/api/auth/sessions/s-other/revoke/") return new Response(null, { status: 204 });
    if (request.method === "GET" && url.pathname === "/api/auth/devices/") return Response.json(devices);
    if (request.method === "POST" && url.pathname === "/api/auth/devices/d-other/revoke/") {
      devices = devices.filter((device) => device.id !== "d-other");
      return new Response(null, { status: 204 });
    }
    if (request.method === "POST" && url.pathname === "/api/auth/devices/revoke-all/") {
      devices = [];
      return new Response(null, { status: 204 });
    }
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
  it("says each effective permission in a sentence, in its group, ignoring unknown scopes", async () => {
    renderApp("/account", {
      ...me,
      permissions: { "users.view": "own", "audit.view": "all", "brand.new": "all", "roles.manage": "everything" } as unknown as Me["permissions"],
    }, accountServer());
    const permissions = within(await screen.findByRole("region", { name: "Your permissions" }));
    expect(within(permissions.getByRole("list", { name: "Team" })).getAllByRole("listitem").map((item) => item.textContent)).toEqual(["See the team and their rolesOnly yours"]);
    expect(within(permissions.getByRole("list", { name: "Other" })).getByText("brand.new")).toBeVisible(); // no sentence yet: its key
    expect(permissions.getAllByRole("listitem")).toHaveLength(3);
  });

  it("says so when the user has no permission yet", async () => {
    renderApp("/account", me, accountServer());
    expect(await screen.findByText("You have no permissions yet. Ask an Owner for a role.")).toBeVisible();
    expect(within(screen.getByRole("region", { name: "Your permissions" })).queryByRole("listitem")).toBeNull();
  });

  it("shows only what the API supports: profile, sessions, recovery codes, step-up test", async () => {
    renderApp("/account", me, accountServer());
    expect(await screen.findByRole("heading", { name: "My account and security" })).toBeVisible();
    expect(screen.getByText("ann@example.test", { selector: "dd *" })).toBeInTheDocument();
    for (const missing of [/change (my )?password/i, /edit profile/i, /change email/i, /sign out all/i]) {
      expect(screen.queryByRole("button", { name: missing })).toBeNull();
    }
    expect(screen.queryByLabelText(/password/i)).toBeNull();
    const list = await screen.findByRole("list", { name: "Signed-in sessions" });
    expect(within(list).getAllByRole("button", { name: "Sign out" })).toHaveLength(1); // not the current session
    expect(list).toHaveTextContent("Signed in 3 Dec 2026, 11:00 · last seen 3 Dec 2026, 12:00"); // Cairo time
  });

  it.each([["en", "Signed-in sessions", "last seen 3 Dec 2026, 12:00"], ["ar", "الأماكن اللي مسجّل منها", "آخر ظهور 3 ديسمبر 2026، 12:00"]] as const)("in %s, on a phone the two times take a line each, with no dot left between them", async (language, name, last) => {
    renderApp("/account", { ...me, language }, accountServer());
    const seen = within(await screen.findByRole("list", { name })).getAllByText(last, { exact: false }).find((part) => part.tagName === "SPAN" && part.classList.contains("max-[640px]:block"))!;
    expect(within(seen).getByText("·")).toHaveClass("max-[640px]:hidden");
  });

  it("signs out another session", async () => {
    const { fetch } = renderApp("/account", me, accountServer());
    const user = userEvent.setup();
    const list = await screen.findByRole("list", { name: "Signed-in sessions" });
    await user.click(within(list).getByRole("button", { name: "Sign out" }));
    await waitFor(() => expect(fetch.mock.calls.some(([request]) => new URL((request as Request).url).pathname === "/api/auth/sessions/s-other/revoke/")).toBe(true));
  });

  it("says why another session could not be signed out", async () => {
    const serve = accountServer();
    renderApp("/account", me, (request, url) => url.pathname.endsWith("/s-other/revoke/") ? apiError(429, "throttled") : serve(request, url));
    await userEvent.setup().click(within(await screen.findByRole("list", { name: "Signed-in sessions" })).getByRole("button", { name: "Sign out" }));
    expect(await within(screen.getByRole("region", { name: "Signed-in sessions" })).findByRole("alert")).toBeVisible();
  });

  it("has no English left in Arabic, and is the Security tab of Settings", async () => {
    renderApp("/account", { ...me, language: "ar", permissions: { "users.view": "own" }, dangerous_suspended_until: "2026-12-04T09:00:00Z" }, accountServer(trustedDevices));
    await screen.findByText("Chrome on Android");
    const main = screen.getByRole("main");
    expect(within(main).getByRole("link", { name: "الأمان" })).toHaveAttribute("aria-current", "page");
    const words = (main.textContent ?? "").replace(/Firefox on Mac|Chrome on Android|ann@example\.test|Ann|Owner/g, "").match(/[A-Za-z]{2,}/g) ?? [];
    expect(words).toEqual([]);
  });

  it.each([
    ["en", "Permissions that start later", /\(everyone's, not only yours\): starts on 4 Dec 2026, 12:00\.$/, /\(only yours\): starts on 5 Dec 2026, 12:00\.$/, "Only yours"],
    ["ar", "صلاحيات هتبدأ بعدين", /\(للكل مش بتاعك بس\): هتبدأ 4 ديسمبر 2026، 12:00\.$/, /\(بتاعك بس\): هتبدأ 5 ديسمبر 2026، 12:00\.$/, "بتاعك بس"],
  ] as const)("says which permissions start later, by name and reach, also when a narrower one is held now (%s)", async (language, title, wider, own, held) => {
    renderApp("/account", { ...me, language, permissions: { "users.manage": "own" }, pending_permissions: [
      { key: "users.manage", scope: "all", effective_at: "2026-12-04T10:00:00Z" }, { key: "a.later_one", scope: "own", effective_at: "2026-12-05T10:00:00Z" }] }, accountServer());
    const rows = within(await screen.findByRole("list", { name: title })).getAllByRole("listitem");
    expect(rows[0]!.textContent).toMatch(wider);
    expect(rows[0]).not.toHaveTextContent("users.manage");
    expect(rows[1]!.textContent).toMatch(own);
    expect(screen.getByText(held)).toBeVisible();
  });

  it("does not say that a person has no permissions above the ones that start later", async () => {
    renderApp("/account", { ...me, permissions: {}, pending_permissions: [{ key: "users.manage", scope: "all", effective_at: "2026-12-04T10:00:00Z" }] }, accountServer());
    await screen.findByRole("list", { name: "Permissions that start later" });
    expect(screen.queryByText(/You have no permissions yet/)).toBeNull();
  });

  it.each([["en", "Roles", "Owner, Support"], ["ar", "الأدوار", "مالك، Support"]] as const)("names the person's roles (%s)", async (language, label, names) => {
    renderApp("/account", { ...me, language, roles: [{ id: "r1", name: "Owner", is_system: true }, { id: "r2", name: "Support" }] }, accountServer());
    expect((await screen.findByText(label, { selector: "dt" })).nextSibling).toHaveTextContent(names);
  });

  it("lists trusted devices and refreshes the list after individual and bulk revocation", async () => {
    const { fetch } = renderApp("/account", me, accountServer(trustedDevices));
    const user = userEvent.setup();
    const section = within(await screen.findByRole("region", { name: "Trusted devices" }));
    const list = within(await section.findByRole("list", { name: "Trusted devices" }));
    expect(section.getByText("Risky actions still ask for your code every time.")).toBeVisible();
    expect(section.getByText(/Signing out on a device also forgets it/)).toBeVisible();
    const [current, other] = list.getAllByRole("listitem");
    expect(current).toHaveTextContent("Firefox on Mac");
    expect(current).toHaveTextContent("This device");
    expect(current).toHaveTextContent("Last used 3 Dec 2026, 12:00 · Trusted until 2 Jan 2027, 11:00");
    expect(other).toHaveTextContent("Chrome on Android");
    expect(other).not.toHaveTextContent("This device");

    await user.click(within(other!).getByRole("button", { name: "Revoke" }));
    await waitFor(() => expect(section.queryByText("Chrome on Android")).not.toBeInTheDocument());
    expect(section.getByText("Firefox on Mac")).toBeVisible();
    expect(requestsOf(fetch)).toContain("POST /api/auth/devices/d-other/revoke/");

    await user.click(section.getByRole("button", { name: "Revoke all" }));
    expect(await section.findByText("No trusted devices")).toBeVisible();
    expect(requestsOf(fetch)).toContain("POST /api/auth/devices/revoke-all/");
  });

  it("says which session is on a trusted device, and signing it out refreshes the devices too", async () => {
    const { fetch } = renderApp("/account", me, accountServer(trustedDevices));
    const user = userEvent.setup();
    const list = within(await screen.findByRole("list", { name: "Signed-in sessions" }));
    const [current, other] = list.getAllByRole("listitem");
    expect(other).toHaveTextContent("On a trusted device: signing it out also forgets the device.");
    expect(current).not.toHaveTextContent("trusted device");
    await screen.findByText("Chrome on Android");
    const before = requestsOf(fetch).filter((call) => call === "GET /api/auth/devices/").length;
    await user.click(within(other!).getByRole("button", { name: "Sign out" }));
    await waitFor(() =>
      expect(requestsOf(fetch).filter((call) => call === "GET /api/auth/devices/").length).toBeGreaterThan(before),
    );
  });

  it("the trusted devices section reads in Egyptian Arabic, right to left", async () => {
    renderApp("/account", { ...me, language: "ar" }, accountServer(trustedDevices));
    const section = within(await screen.findByRole("region", { name: "الأجهزة الموثوقة" }));
    const list = within(await section.findByRole("list", { name: "الأجهزة الموثوقة" }));
    expect(document.documentElement.dir).toBe("rtl");
    expect(section.getByText("الإجراءات الحساسة هتفضل تطلب منك الكود كل مرة.")).toBeVisible();
    expect(list.getAllByRole("listitem")[0]).toHaveTextContent("الجهاز ده");
    expect(list.getAllByRole("button", { name: "إلغاء" })).toHaveLength(2);
    expect(section.getByRole("button", { name: "إلغاء الكل" })).toBeVisible();
  });

  it("shows an empty state when no devices are trusted", async () => {
    renderApp("/account", me, accountServer());
    const section = within(await screen.findByRole("region", { name: "Trusted devices" }));
    expect(await section.findByText("No trusted devices")).toBeVisible();
    expect(section.queryByRole("button", { name: "Revoke all" })).not.toBeInTheDocument();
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
});
