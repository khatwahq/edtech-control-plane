import { act, cleanup, configure, renderHook, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { Provider } from "react-redux";
import { toast } from "sonner";

import { makeStore } from "@/app/store";
import { BOARD_AR } from "@/i18n/designBoards";
import { apiError, meWith, page } from "@/test/api";
import { renderApp } from "@/test/renderApp";

import { FAILURE_TEXT, REFUSAL_TEXT, SITE_MAY_BE_DOWN, WAITING_TEXT, outcomeOf } from "./libraryCodes";
import { useHeldRequest } from "./libraryRequests";
import { type LibraryJob, type LibraryServer, type LibraryStep, type VideoLibrary, useRequestLibraryJobMutation } from "./videoApi";

/** The card against answers in the exact form of the API that sets a library up by itself (backend video/library_setup.py, remote/video_setup_jobs.py). */
configure({ asyncUtilTimeout: 5000 });

const VALUE = "made-up-value-for-this-test-9953"; // no real key looks like this
const LIBRARY = "11111111-1111-4111-8111-111111111111";
const AT = "2026-12-30T10:00:00Z", LATER = "2026-12-30T10:05:00Z";
const CLIENT = { id: "c1", name: "Client A", slug: "client-a", kind: "customer", stage: "uat", status: "active", support_policy: "stop", support_until: null, contract_start: null, contract_end: null, notes: "", domain: "a.example.test", version: 1,
  pinned_release: null, pinned_release_tag: null, pin_attention: null, update_eligibility: { allowed: true, reason: "support_active" }, created_at: "2026-12-02T10:00:00Z", updated_at: "2026-12-02T10:00:00Z", contacts: [] };
type Part = [state: LibraryStep["state"], code?: string, servers?: LibraryServer[]];
const row = (label: string, state: LibraryServer["state"], failure_code = ""): LibraryServer => ({ server: label, label, state, failure_code, at: ["done", "failed", "unknown"].includes(state) ? AT : null });
const steps = (...parts: [Part, Part, Part, Part]): LibraryStep[] => (["create", "settings", "server", "test"] as const).map((name, index) => {
  const [state, failure_code = "", servers] = parts[index]!;
  return { name, state, failure_code, at: ["done", "failed", "unknown"].includes(state) ? AT : null, ...(servers && { servers }) };
});
const job = (extra: Partial<LibraryJob>): LibraryJob => ({ id: "j1", action: "setup", state: "done", failure_code: "", library_name: "client-a", domains: [], test_sent: null, library_id: LIBRARY, settings_before: [], settings: [], created_at: AT, finished_at: AT, needs: null, ...extra });
/** As the API sends it: `server` and `connected_at` are still there beside `connection`. */
const library = (newest: Partial<LibraryJob> | null, extra: Partial<VideoLibrary> = {}): VideoLibrary => ({ library_version: 1, library_id: LIBRARY, connected_at: null, server: { command: "sudo bash /usr/local/lib/edtech/video-install.sh --library x" }, connection: null, old_key: null, job: newest && job(newest), ...extra });
const holds = (...servers: [label: string, set_at: string | null][]): Partial<VideoLibrary> => ({ connected_at: AT, connection: { connected_at: AT, key_last4: "x7Qp", key_set_at: AT, servers: servers.map(([label, set_at]) => ({ server: label, label, set_at })) } });
const WAITS_FOR_KEY = steps(["done"], ["done"], ["waiting", "", [row("web-1", "waiting")]], ["waiting"]);
const ALL_DONE = steps(["done"], ["done"], ["done", "", [row("web-1", "done")]], ["done"]);

const START = ["Set up the library", "Finish the setup", "Try again", "It is put right, go on"];

describe.each(["en", "ar"] as const)("The video library with the API that sets it up (%s)", (language) => {
  const say = (text: string) => { const found = language === "ar" ? BOARD_AR[text] : text.replace(/ · (control|state)$/, ""); if (!found) throw new Error(`no Arabic: ${text}`); return found; };
  const words = (element: Element | null) => (element?.textContent ?? "").replace(/[\u2066-\u2069]/g, "");
  function open(answer: VideoLibrary, { who = "owner", client = {}, write = () => Response.json(answer, { status: 202 }) }: { who?: "owner" | "manager" | "viewer"; client?: object; write?: () => Response } = {}) {
    const sent: { path: string; body: unknown }[] = [];
    const reads = { count: 0 };
    const keys = ["clients.view", "servers.view", "video.view", ...(who === "viewer" ? [] : ["video.manage"])];
    renderApp("/clients/c1?tab=platform", { ...meWith(...keys), language, roles: [{ id: "r0", name: who === "owner" ? "Owner" : "Operations", is_system: who === "owner" }] }, async (request, url) => {
      if (url.pathname === "/api/clients/c1/") return Response.json({ ...CLIENT, ...client });
      if (url.pathname === "/api/servers/") return Response.json(page([]));
      if (url.pathname === "/api/clients/c1/running/") return Response.json({ results: [] });
      if (!url.pathname.startsWith("/api/video/")) return undefined;
      if (request.method === "GET") { reads.count += 1; return Response.json(answer); }
      sent.push({ path: url.pathname.replace("/api/video/clients/c1/library/", ""), body: await request.json() });
      return write();
    });
    return { sent, reads };
  }
  const section = async () => (await screen.findByRole("heading", { name: say("Video library (VStream)"), level: 2 })).closest("section")!;
  const items = async () => [...within(await section()).getByRole("list", { name: say("Steps of the setup") }).children];
  const start = async () => { const at = within(await section()); return START.filter((name) => at.queryByRole("button", { name: say(name) })); };
  const field = () => screen.queryByLabelText(say("The library's key"));

  it.each(["key_unreadable", "key_refused", "key_of_account"])("%s: the step says why, no server got the key, and its Owner has the field again", async (code) => {
    open(library({ state: "failed", failure_code: code, needs: "library_key", steps: steps(["done"], ["done"], ["failed", code, [row("web-1", "waiting")]], ["waiting"]) }));
    const step = (await items())[2]!;
    expect(words(step)).toContain(say(FAILURE_TEXT[code]!));
    expect(FAILURE_TEXT[code]).toMatch(/no server got it/);
    expect(words(step)).not.toContain(code);
    expect(field()).toBeVisible();
    expect(await start()).toEqual([]);
  });

  it("key_unproven, the first client of all: no failure and nobody's mistake, what to do in VStream, and the field", async () => {
    open(library({ state: "failed", failure_code: "key_unproven", needs: "library_key", steps: steps(["done"], ["done"], ["failed", "key_unproven", [row("web-1", "waiting")]], ["waiting"]) }));
    const at = await section();
    expect(words((await items())[2]!)).toContain(say(WAITING_TEXT.key_unproven![1]));
    expect(words(at)).not.toContain(say("Failed"));
    expect(at.querySelector("[class*=text-bad], [class*=bg-bad], [role=alert]")).toBeNull();
    expect(field()).toBeVisible();
  });

  it("a server that was moved to another client is told as that, not as a change of the client's domain", async () => {
    open(library({ state: "failed", failure_code: "client_changed", steps: steps(["done"], ["done"], ["failed", "client_changed", [row("web-1", "failed", "client_changed"), row("web-2", "done")]], ["waiting"]) }));
    const at = words(await section());
    expect(at).toContain(say("This server was moved to another client meanwhile, so the panel stopped there. The panel changed nothing on the client's site. Check the client's servers in the panel, then try again."));
    expect(at).not.toContain(say(FAILURE_TEXT.client_changed!));
  });

  it("a site that may be down: said first, the next server is not reached yet, and no key is asked for before a person put it right", async () => {
    open(library({ action: "rotate", state: "failed", failure_code: "rollback_failed", needs: "library_key", steps: steps(["done"], ["done"], ["failed", "rollback_failed", [row("web-1", "failed", "rollback_failed"), row("web-2", "waiting"), row("web-3", "waiting", "not_deployed")]], ["waiting"]) }));
    const at = within(await section());
    expect(at.getAllByRole("alert").map(words)).toEqual([say(SITE_MAY_BE_DOWN) + say(FAILURE_TEXT.rollback_failed!)]);
    const rows = within(at.getByRole("list", { name: say("Servers") })).getAllByRole("listitem").map(words);
    expect(rows[1]).toBe(`web-2${say("Not reached yet · state")}`);
    expect(rows[2]).toContain(say("Waiting for the first deploy"));
    expect(field()).toBeNull();
    expect(at.queryByText(say("The setup waits for the library's own key."))).toBeNull();
    expect(await start()).toEqual(["It is put right, go on"]);
  });

  it("a lost answer with another server left: that one is not reached yet, and the key is asked for", async () => {
    open(library({ action: "rotate", state: "unknown", failure_code: "lost", needs: "library_key", steps: steps(["done"], ["done"], ["unknown", "lost", [row("web-1", "unknown", "lost"), row("web-2", "waiting")]], ["waiting"]) }));
    expect(within(within(await section()).getByRole("list", { name: say("Servers") })).getAllByRole("listitem").map(words)).toEqual([`web-1${say("Not sure")}`, `web-2${say("Not reached yet · state")}`]);
    expect(field()).toBeVisible();
    expect(words(await section())).not.toContain(say("The change may have been made."));
  });

  /** One server with more fields than every version of the API sends; `job` null: after a check, which has no steps. */
  const withRow = (more: { current?: boolean; unsure?: boolean }, parts?: LibraryStep[]) => library(parts ? { steps: parts } : { action: "check", steps: undefined, needs: undefined },
    { connected_at: AT, connection: { connected_at: AT, key_last4: "x7Qp", key_set_at: AT, servers: [{ server: "web-1", label: "web-1", set_at: AT, ...more }] } });
  it.each([["after a check", undefined], ["after a setup that ended well", ALL_DONE]])("`unsure` of a server, %s: true is never connected, false and absent are", async (_case, parts) => {
    for (const unsure of [true, false, undefined]) {
      open(withRow(unsure === undefined ? {} : { unsure }, parts));
      const step = words((await items())[2]!);
      if (unsure) {
        expect(step).toContain(say("Not sure"));
        expect(step).toContain(say(FAILURE_TEXT.lost!));
        expect(step).not.toContain(say("Done · state"));
        expect(step).not.toContain("x7Qp");
      } else expect(step).toContain(say("Done · state"));
      expect((await start()).length).toBe(unsure ? 1 : 0);
      cleanup();
    }
  });

  it("no connection at all, after a check: it says only what the panel knows, as a first setup may have been lost", async () => {
    open(library({ action: "check", steps: undefined, needs: undefined }));
    const step = words((await items())[2]!);
    expect(step).toContain(say("The panel knows of no server that has the library's values."));
    expect(words(document.querySelector("main"))).not.toMatch(/not connected|ماتوصّلتش/);
    expect(await start()).toEqual(["Finish the setup"]);
  });

  it("`unsure` stays said while the setup asks for the key", async () => {
    open({ ...withRow({ unsure: true }, WAITS_FOR_KEY), job: job({ needs: "library_key", steps: WAITS_FOR_KEY }) });
    expect(words((await items())[2]!)).toContain(say("Not sure"));
    expect(field()).toBeVisible();
  });

  it("`current` of a server: false is not done, true is, whatever the times say; absent, the times decide", async () => {
    const OLD = "2026-12-29T10:00:00Z";
    for (const [current, set_at, done] of [[true, OLD, true], [false, AT, false], [undefined, AT, true], [undefined, OLD, false]] as const) {
      open(library({ steps: ALL_DONE }, { connected_at: AT, connection: { connected_at: AT, key_last4: "x7Qp", key_set_at: AT, servers: [{ server: "web-1", label: "web-1", set_at, ...(current !== undefined && { current }) }] } }));
      expect(words((await items())[2]!).includes(say("Done · state"))).toBe(done);
      expect(await start()).toEqual(done ? [] : ["Finish the setup"]);
      cleanup();
    }
  });

  it("`key_expired` of the job: true says it plainly, false says nothing, absent only what the time allows", async () => {
    const SURE = "The pasted key waited for more than ten minutes, so the panel erased it, and no server got it. It has to be pasted again.";
    for (const [key_expired, text] of [[true, SURE], [false, null], [undefined, LATE]] as const) {
      open(library({ finished_at: "2026-12-30T10:30:00Z", needs: "library_key", steps: WAITS_FOR_KEY, ...(key_expired !== undefined && { key_expired }) }));
      await section();
      for (const one of [SURE, LATE]) expect(screen.queryAllByText(say(one))).toHaveLength(one === text ? 1 : 0);
      expect(field()).toBeVisible();
      cleanup();
    }
  });

  it("no connection to the client's server: nothing was changed there, and it can be tried again", async () => {
    open(library({ state: "failed", failure_code: "unreachable", steps: steps(["done"], ["done"], ["failed", "unreachable", [row("web-1", "failed", "unreachable")]], ["waiting"]) }));
    expect(words((await items())[2]!)).toContain(say(FAILURE_TEXT.unreachable!));
    expect(FAILURE_TEXT.unreachable).toMatch(/changed nothing on the client's site\. Try again/);
    expect(await start()).toEqual(["Try again"]);
  });

  it.each(["not_deployed", "no_server", "server_scripts_too_old"])("a setup that ended waiting for %s is no failure, and can be gone on from: nothing starts it again by itself", async (code) => {
    const { sent } = open(library({ steps: steps(["done"], ["done"], ["waiting", code, code === "no_server" ? [] : [row("web-1", "waiting", code)]], ["waiting"]) }));
    const at = await section();
    expect(at.querySelector("[class*=text-bad], [class*=bg-bad], [class*=warn], [role=alert]")).toBeNull();
    expect(words(at)).not.toContain(say("Failed"));
    expect(await start()).toEqual(["Finish the setup"]);
    await userEvent.setup().click(within(at).getByRole("button", { name: say("Finish the setup") }));
    await waitFor(() => expect(sent).toEqual([{ path: "setup/", body: { version: 1 } }]));
  });

  it("a wait for a deploy or a server says that somebody has to finish it", async () => {
    open(library({ steps: steps(["done"], ["done"], ["waiting", "not_deployed", [row("web-1", "waiting", "not_deployed")]], ["waiting"]) }), { who: "viewer" });
    expect(words((await items())[2]!)).toContain(say("The client's platform has to be deployed on the server first. After that, the setup still has to be finished: it does not go on by itself."));
    expect(await start()).toEqual([]);
    expect(within(await section()).getByText(say("The next step is for someone who may manage clients' video."))).toBeVisible();
  });

  it("the server's answer was lost: it says that the key will be asked for again, whatever the server says", async () => {
    open(library({ state: "unknown", failure_code: "lost", steps: steps(["done"], ["done"], ["unknown", "lost", [row("web-1", "unknown", "lost")]], ["waiting"]) }, holds(["web-1", AT])));
    const step = words((await items())[2]!);
    expect(step).toContain(say(FAILURE_TEXT.lost!));
    expect(FAILURE_TEXT.lost).toMatch(/needs the library's key again, even if the server already has it/);
    expect(step).not.toContain("x7Qp"); // which key it has now is what nobody knows
    expect(await start()).toEqual(["Try again"]);
  });

  it("the worker stopped while it changed something: not sure, and not called a lost answer", async () => {
    open(library({ state: "unknown", failure_code: "worker_lost", steps: steps(["done"], ["done"], ["unknown", "worker_lost", [row("web-1", "unknown", "worker_lost")]], ["waiting"]) }));
    const step = words((await items())[2]!);
    expect(step).toContain(say("Not sure"));
    expect(step).toContain(say("The work stopped before its end, so this may have been done. The panel looks first, before it repeats anything."));
    expect(await start()).toEqual(["Try again"]);
  });

  it("a job that ended before the worker took it leaves no step waiting in line", async () => {
    open(library({ state: "failed", failure_code: "not_started", steps: steps(["done"], ["queued"], ["waiting"], ["waiting"]) }));
    expect(words((await items())[1]!)).not.toContain(say("Waiting · state"));
    expect(within(await section()).getByText(say(FAILURE_TEXT.not_started!))).toBeVisible();
    expect(await start()).toEqual(["Try again"]);
  });

  const LATE = "This request took more than ten minutes, and a pasted key is kept for ten at most. If one was pasted, the panel erased it, and no server got it.";
  it.each([["2026-12-30T10:10:01Z", true], ["2026-12-30T10:09:00Z", false]] as const)("the key is asked for again after a request that ended at %s: a late one is explained: %s", async (finished_at, late) => {
    open(library({ finished_at, needs: "library_key", steps: WAITS_FOR_KEY }));
    await section();
    expect(field()).toBeVisible();
    expect(screen.queryAllByText(say(LATE))).toHaveLength(late ? 1 : 0);
  });

  it("the field says what becomes of the key: sealed for ten minutes at most", async () => {
    open(library({ needs: "library_key", steps: WAITS_FOR_KEY }));
    await section();
    expect(field()).toHaveAccessibleDescription(say("It goes to the client's servers. Until then the panel keeps it sealed, for ten minutes at most."));
  });

  it.each([["a manager", "manager", {}, "An Owner adds the library's key here."], ["a viewer", "viewer", {}, "An Owner adds the library's key here."], ["an archived client", "owner", { status: "archived" }, "The setup waits for the library's own key."]] as const)("needs the key: %s has no field, and reads who adds it or that it is missing", async (_case, who, client, text) => {
    open(library({ needs: "library_key", steps: WAITS_FOR_KEY }), { who, client });
    expect(within(await section()).getByText(say(text))).toBeVisible();
    expect(document.querySelector("input[type=password]")).toBeNull();
    if ("status" in client) expect(screen.queryByText(say("An Owner adds the library's key here."))).toBeNull();
  });

  it.each([[400, "invalid_library_key", "invalid_library_key"], [400, "invalid", "invalid_library_key"], [409, "worker_not_ready", "worker_not_ready"], [403, "owner_required", "owner_required"]] as const)("a key refused with %i %s is told in words, and is gone from the field", async (status, code, as) => {
    const user = userEvent.setup();
    const { sent } = open(library({ needs: "library_key", steps: WAITS_FOR_KEY }), { write: () => apiError(status, code, { message: `made up: ${VALUE}` }) });
    await section();
    await user.type(field()!, VALUE);
    await user.click(screen.getByRole("button", { name: say("Send the key") }));
    expect(words(await screen.findByText((_text, element) => element?.getAttribute("role") === "alert" && words(element).startsWith(say(REFUSAL_TEXT[as]!))))).not.toContain(VALUE);
    expect(field()).toHaveValue("");
    expect(sent).toEqual([{ path: "setup/", body: { version: 1, library_key: VALUE } }]);
  });

  it("no older key is left: said in words, and the page reads again", async () => {
    const user = userEvent.setup();
    const { reads } = open(library({ steps: ALL_DONE }, { ...holds(["web-1", AT]), old_key: { last4: "a1B2", since: AT } }), { write: () => apiError(409, "no_old_key") });
    const at = within(await section());
    const before = reads.count;
    await user.click(at.getByRole("button", { name: say("I deleted the old key") }));
    expect(await at.findByText(say(REFUSAL_TEXT.no_old_key!))).toBeVisible();
    await waitFor(() => expect(reads.count).toBeGreaterThan(before));
  });

  it.each([["has nothing yet", null], ["still has the older key", "2026-12-29T10:00:00Z"]])("after a setup that ended well, a server that %s is not called done", async (_case, set_at) => {
    open(library({ steps: ALL_DONE }, holds(["web-1", AT], ["web-2", set_at])));
    const step = (await items())[2]!;
    const rows = within(step as HTMLElement).getAllByRole("listitem").map(words);
    expect(rows[0]).toContain(say("Done · state"));
    expect(rows[1]).toBe("web-2");
    expect(await start()).toEqual(["Finish the setup"]);
  });

  it("the same after a check, which has no steps; and with every server it is done", async () => {
    open(library({ action: "check", steps: undefined, needs: undefined }, holds(["web-1", AT], ["web-2", null])));
    expect(await start()).toEqual(["Finish the setup"]);
  });

  it("a library connected by hand before: what its servers hold is not known, so the setup can look", async () => {
    open(library({ action: "connect", test_sent: true }, { connected_at: AT }));
    expect(words((await items())[2]!)).not.toContain(say("Done · state"));
    expect(words((await items())[3]!)).toContain(say("Test message asked for"));
    expect(await start()).toEqual(["Finish the setup"]);
  });

  it.each([
    ["nobody has it", steps(["done"], ["done"], ["failed", "rolled_back", [row("web-1", "failed", "rolled_back")]], ["waiting"]), "rotate/"],
    ["the settings stopped it", steps(["done"], ["failed", "network"], ["waiting"], ["waiting"]), "rotate/"],
    ["one server has it", steps(["done"], ["done"], ["failed", "deploy_running", [row("web-1", "done"), row("web-2", "failed", "deploy_running")]], ["waiting"]), "setup/"],
    ["only the test message is left", steps(["done"], ["done"], ["done", "", [row("web-1", "done")]], ["failed", "test_not_sent"]), "setup/"],
  ] as const)("a new key that did not get through is asked for again as a new key, until a server has it: %s", async (_case, parts, path) => {
    const { sent } = open(library({ action: "rotate", state: "failed", failure_code: "x", steps: [...parts] }, holds(["web-1", LATER])));
    await userEvent.setup().click(within(await section()).getByRole("button", { name: say("Try again") }));
    await waitFor(() => expect(sent.map((one) => one.path)).toEqual([path]));
  });

  it("before a new key, it says that an Owner makes and pastes it: the panel makes none", async () => {
    const user = userEvent.setup(), told = vi.spyOn(toast, "success");
    open(library({ steps: ALL_DONE }, holds(["web-1", AT])));
    await user.click(within(await section()).getByRole("button", { name: say("More actions") }));
    await user.click(await screen.findByRole("menuitem", { name: say("Make a new key") }));
    const ask = within(await screen.findByRole("alertdialog"));
    expect(ask.getByText(say("An Owner makes the new key in VStream and pastes it here. The panel then puts it on the client's servers, and the site's API restarts, for about a minute. After that, the old key has to be deleted in VStream: the panel reminds you."))).toBeVisible();
    await user.click(ask.getByRole("button", { name: say("Make a new key") }));
    await waitFor(() => expect(told).toHaveBeenCalledWith(say("Asked for. When the panel is ready, an Owner pastes the new key here.")));
  });
});

it("what is held for one client is never told of the next one", async () => {
  vi.stubGlobal("fetch", vi.fn(() => new Promise(() => {})));
  const store = makeStore();
  const { result, rerender } = renderHook(({ id }) => ({ ...useHeldRequest(id), ask: useRequestLibraryJobMutation()[0] }), { initialProps: { id: "c1" }, wrapper: ({ children }: { children: ReactNode }) => <Provider store={store}>{children}</Provider> });
  act(() => void result.current.ask({ clientId: "c1", action: "setup", version: 0 }));
  await waitFor(() => expect(result.current.held).not.toBeNull());
  rerender({ id: "c2" });
  expect(result.current.held).toBeNull();
  rerender({ id: "c1" });
  expect(result.current.held).not.toBeNull();
});

it("an unknown end of a setup or a new key never sends anybody to VStream", () => {
  for (const action of ["setup", "rotate"] as const) expect(outcomeOf(job({ action, state: "unknown", failure_code: "lost" }))).toEqual({ said: [FAILURE_TEXT.lost], next: [] });
});

it("has words for every code that the setup's own worker can end with", () => {
  const source = Object.values(import.meta.glob<string>("../../../../backend/remote/video_setup_jobs.py", { query: "?raw", import: "default", eager: true }))[0];
  if (!source) return; // this branch is older than that API
  const codes = [...source.matchAll(/_Stop\("(\w+)"/g), ...(/_FROM_SERVER = \{([^}]*)\}/.exec(source)?.[1] ?? "").matchAll(/"(\w+)"/g)].map((match) => match[1]!);
  expect(codes.length).toBeGreaterThan(10);
  expect(codes.filter((code) => !(code in FAILURE_TEXT) && !(code in WAITING_TEXT))).toEqual([]);
});
