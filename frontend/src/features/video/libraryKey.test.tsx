import { act, configure, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { MockInstance } from "vitest";

import { BOARD_AR } from "@/i18n/designBoards";
import { apiError, meWith, page } from "@/test/api";
import { renderApp } from "@/test/renderApp";

import type { LibraryJob, VideoLibrary } from "./videoApi";

configure({ asyncUtilTimeout: 5000 });

/** Made up: no real key looks like this. */
const VALUE = "made-up-value-for-this-test-8842";
const CLIENT = { id: "c1", name: "Client A", slug: "client-a", kind: "customer", stage: "uat", status: "active", support_policy: "stop", support_until: null, contract_start: null, contract_end: null, notes: "", domain: "a.example.test", version: 1,
  pinned_release: null, pinned_release_tag: null, pin_attention: null, update_eligibility: { allowed: true, reason: "support_active" }, created_at: "2026-12-02T10:00:00Z", updated_at: "2026-12-02T10:00:00Z", contacts: [] };
const AT = "2026-12-30T10:00:00Z";
const asking = (extra: Partial<LibraryJob> = {}): VideoLibrary => ({ library_version: 4, library_id: "11111111-1111-4111-8111-111111111111", connection: null, old_key: null, job: {
  id: "j1", action: "setup", state: "done", failure_code: "", library_name: "client-a", domains: [], library_id: "11111111-1111-4111-8111-111111111111", settings_before: [], settings: [], created_at: AT, finished_at: AT, needs: "library_key",
  steps: [{ name: "create", state: "done", failure_code: "", at: AT }, { name: "settings", state: "done", failure_code: "", at: AT }, { name: "server", state: "waiting", failure_code: "", at: null }, { name: "test", state: "waiting", failure_code: "", at: null }], ...extra,
} });

function open(library: VideoLibrary, answer: (body: string) => Response | Promise<Response>, language: "en" | "ar" = "en", owner = true) {
  const sent: { path: string; body: string }[] = [];
  let proven = false;
  const app = renderApp("/clients/c1?tab=platform", { ...meWith("clients.view", "servers.view", "video.view", "video.manage"), language, roles: [{ id: "r0", name: owner ? "Owner" : "Operations", is_system: owner }] }, async (request, url) => {
    if (url.pathname === "/api/clients/c1/") return Response.json(CLIENT);
    if (url.pathname === "/api/servers/") return Response.json(page([]));
    if (url.pathname === "/api/clients/c1/running/") return Response.json({ results: [] });
    if (url.pathname === "/api/auth/step-up/") { proven = true; return new Response(null, { status: 204 }); }
    if (!url.pathname.startsWith("/api/video/")) return undefined;
    if (request.method === "GET") return Response.json(library);
    if (!proven) return apiError(403, "step_up_required", { purpose: "video.client" });
    const body = await request.text();
    sent.push({ path: url.pathname.replace("/api/video/clients/c1/library/", ""), body });
    return answer(body);
  });
  return { ...app, sent };
}
const say = (language: "en" | "ar", text: string) => (language === "ar" ? BOARD_AR[text]! : text);
const field = async (language: "en" | "ar" = "en") => await screen.findByLabelText(say(language, "The library's key")) as HTMLInputElement;
const dialog = async () => within(await screen.findByRole("dialog"));

describe("the library's key, pasted once", () => {
  const calls: unknown[][] = [];
  let stored: MockInstance;
  beforeEach(() => {
    calls.length = 0;
    stored = vi.spyOn(Storage.prototype, "setItem"); // both kinds of web storage
    for (const name of ["log", "info", "warn", "error", "debug"] as const) vi.spyOn(console, name).mockImplementation((...args) => { calls.push(args); });
  });
  afterEach(() => vi.restoreAllMocks());

  /** Everywhere a value could stay: the whole store, the page with its fields, the address, the browser's storage and the console. */
  function nowhere({ store, router }: Pick<ReturnType<typeof open>, "store" | "router">) {
    const said = calls.map((args) => args.map((arg) => (arg instanceof Error ? `${arg.message}${arg.stack}` : typeof arg === "string" ? arg : JSON.stringify(arg))).join(" ")).join("\n");
    const fields = [...document.querySelectorAll("input, textarea")].map((item) => (item as HTMLInputElement).value).join("\n");
    for (const place of [JSON.stringify(store.getState()), document.documentElement.outerHTML, fields, JSON.stringify(router.state.location), JSON.stringify(stored.mock.calls), document.cookie, said]) expect(place).not.toContain(VALUE);
  }

  it.each([
    ["success", () => Response.json(asking({ needs: null }), { status: 202 }), false],
    ["a refusal that repeats the value", (body: string) => apiError(409, "something_new", { message: `Not taken: ${body}`, fields: { library_key: [`Not taken: ${body}`] } }), true],
    ["a refusal it knows", () => apiError(409, "job_active"), true],
    ["a server error", (body: string) => apiError(500, "server_error", { message: body }), true],
    ["no network", () => Promise.reject(new TypeError("Failed to fetch")), true],
  ] as [string, (body: string) => Response | Promise<Response>, boolean][])("after %s it is nowhere in the browser", async (_case, answer, refused) => {
    const user = userEvent.setup();
    const app = open(asking(), answer);
    const input = await field();
    await user.click(input);
    await user.paste(VALUE);
    await user.click(screen.getByRole("button", { name: "Send the key" }));
    expect(input).toHaveValue(""); // at once, before any answer
    const ask = await dialog();
    nowhere(app); // while the person types the code
    await user.type(ask.getByRole("textbox"), "135790");
    await user.click(ask.getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(app.sent).toEqual([{ path: "setup/", body: JSON.stringify({ version: 4, library_key: VALUE }) }]));
    if (refused) expect(await screen.findByText(/The field was emptied\. Paste the key again\./)).toBeVisible();
    await waitFor(() => expect(JSON.stringify(app.store.getState())).not.toContain("sendLibraryKey")); // the request itself is gone from the store
    await act(async () => {});
    nowhere(app);
  });

  it("a refusal for not being an Owner any more says that, and does not ask to paste again", async () => {
    const user = userEvent.setup();
    const app = open(asking(), () => apiError(403, "owner_required"));
    await user.type(await field(), VALUE);
    await user.click(screen.getByRole("button", { name: "Send the key" }));
    const ask = await dialog();
    await user.type(ask.getByRole("textbox"), "135790");
    await user.click(ask.getByRole("button", { name: "Confirm" }));
    expect(await screen.findByText("Only an Owner may add the library's key. Nothing was sent.")).toBeVisible();
    expect(screen.queryByText(/Paste the key again/)).toBeNull();
    nowhere(app);
  });

  it("after a cancelled code it is nowhere, and nothing was sent", async () => {
    const user = userEvent.setup();
    const app = open(asking(), () => Response.json({}, { status: 202 }));
    await user.type(await field(), VALUE);
    await user.click(screen.getByRole("button", { name: "Send the key" }));
    await user.click((await dialog()).getByRole("button", { name: "Cancel" }));
    expect(await screen.findByText(/Paste the key again/)).toBeVisible();
    expect(app.sent).toEqual([]);
    nowhere(app);
  });

  it("after the person leaves the page, sent or not, it is nowhere", async () => {
    const user = userEvent.setup();
    const app = open(asking(), () => Response.json({}, { status: 202 }));
    await user.type(await field(), VALUE);
    await act(() => app.router.navigate("/clients/c1?tab=overview"));
    await waitFor(() => expect(screen.queryByLabelText("The library's key")).toBeNull());
    nowhere(app);
    await act(() => app.router.navigate("/clients/c1?tab=platform"));
    expect(await field()).toHaveValue("");
  });

  it("goes with a new key where that is what waits for it", async () => {
    const user = userEvent.setup();
    const app = open(asking({ action: "rotate" }), () => Response.json({}, { status: 202 }));
    await user.type(await field(), VALUE);
    await user.click(screen.getByRole("button", { name: "Send the key" }));
    const ask = await dialog();
    await user.type(ask.getByRole("textbox"), "135790");
    await user.click(ask.getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(app.sent.map((one) => one.path)).toEqual(["rotate/"]));
  });

  it.each(["en", "ar"] as const)("(%s) is a closed field that no helper fills or reads, with where the key is made", async (language) => {
    open(asking(), () => Response.json({}, { status: 202 }), language);
    const input = await field(language);
    expect(input).toHaveAttribute("type", "password");
    expect(input).toHaveAttribute("autocomplete", "new-password"); // "off" is not kept by browsers for a password
    expect(input).toHaveAttribute("spellcheck", "false");
    expect(input).toHaveAttribute("dir", "ltr");
    expect(input).not.toHaveAttribute("placeholder");
    expect(input).toHaveAccessibleDescription(say(language, "It goes to the client's servers. Until then the panel keeps it sealed, for ten minutes at most."));
    const form = input.closest("form")!;
    expect(form).toHaveTextContent(say(language, "In VStream's dashboard, open this library and make an API key for it alone, not the account's key. Then paste it here, once."));
    expect([...form.querySelectorAll("button")].map((button) => button.textContent)).toEqual([say(language, "Send the key")]); // no "show"
  });

  it.each(["en", "ar"] as const)("(%s) somebody else who manages the library reads that an Owner adds it, and has no field", async (language) => {
    open(asking(), () => Response.json({}, { status: 202 }), language, false);
    expect(await screen.findByText(say(language, "An Owner adds the library's key here."))).toBeVisible();
    expect(document.querySelector("input[type=password]")).toBeNull();
    expect(screen.queryByRole("button", { name: say(language, "Send the key") })).toBeNull();
    expect(screen.queryByRole("button", { name: say(language, "Finish the setup") })).toBeNull(); // it would only ask for the key again
  });

  it.each([["null", { needs: null }], ["absent", { needs: undefined }], ["another thing", { needs: "something_else" }], ["the key, but the job runs", { state: "running" }]] as [string, Partial<LibraryJob>][])("is not there for an Owner either while what is needed is %s", async (_case, extra) => {
    open(asking(extra), () => Response.json({}, { status: 202 }));
    expect(await screen.findByRole("heading", { name: "Connect the server" })).toBeVisible();
    expect(screen.queryByLabelText("The library's key")).toBeNull();
    expect(document.querySelector("input[type=password]")).toBeNull();
  });
});
