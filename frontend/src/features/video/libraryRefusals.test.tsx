import { act, configure, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { BOARD_AR } from "@/i18n/designBoards";
import { apiError, meWith, page } from "@/test/api";
import { renderApp } from "@/test/renderApp";

import { KEY_ASKED_AGAIN, KEY_NOT_SENT, KEY_UNSURE, REFUSAL_TEXT } from "./libraryCodes";
import type { LibraryJob, VideoLibrary } from "./videoApi";

/** A refusal or a lost answer stays in the card, whatever the read after it takes away: the key's field, a button, the whole list of steps. */
configure({ asyncUtilTimeout: 5000 });

const VALUE = "made-up-value-for-this-test-4471"; // no real key looks like this
const LIBRARY = "11111111-1111-4111-8111-111111111111", OTHER = "22222222-2222-4222-8222-222222222222";
const AT = "2026-12-30T10:00:00Z";
const CLIENT = { id: "c1", name: "Client A", slug: "client-a", kind: "customer", stage: "uat", status: "active", support_policy: "stop", support_until: null, contract_start: null, contract_end: null, notes: "", domain: "a.example.test", version: 1,
  pinned_release: null, pinned_release_tag: null, pin_attention: null, update_eligibility: { allowed: true, reason: "support_active" }, created_at: AT, updated_at: AT, contacts: [] };
const steps = (server: "waiting" | "done", code = ""): LibraryJob["steps"] => [{ name: "create", state: "done", failure_code: "", at: AT }, { name: "settings", state: "done", failure_code: "", at: AT }, { name: "server", state: server, failure_code: code, at: null }, { name: "test", state: server, failure_code: "", at: null }];
const library = (job: Partial<LibraryJob> | null, extra: Partial<VideoLibrary> = {}): VideoLibrary => ({ library_version: 1, library_id: LIBRARY, connection: null, old_key: null, ...extra,
  job: job && { id: "j1", action: "setup", state: "done", failure_code: "", library_name: "client-a", domains: [], library_id: LIBRARY, settings_before: [], settings: [], created_at: AT, finished_at: AT, needs: null, ...job } });
const HOLDS: Partial<VideoLibrary> = { connection: { connected_at: AT, key_last4: "x7Qp", key_set_at: AT, servers: [{ server: "s1", label: "web-1", set_at: AT }] } };
const NEEDS_KEY = library({ needs: "library_key", steps: steps("waiting") });
const DONE = library({ steps: steps("done") }, HOLDS);
/** Another person's request is under way: no field and no button of the setup is there. */
const BUSY = library({ id: "j2", state: "running", finished_at: null, steps: steps("waiting") });
type Next = { read?: VideoLibrary | Response; client?: object };

describe.each(["en", "ar"] as const)("What a refusal says outlives what was pressed (%s)", (language) => {
  const say = (text: string) => { const found = language === "ar" ? BOARD_AR[text] : text; if (!found) throw new Error(`no Arabic: ${text}`); return found; };
  /** The first read, then what the panel has from the moment it answered the request. */
  function open(first: VideoLibrary, answer: () => Response | Promise<Response>, next: Next) {
    const state = { read: first as VideoLibrary | Response, client: {} as object, answer, next };
    const app = renderApp("/clients/c1?tab=platform", { ...meWith("clients.view", "servers.view", "video.view", "video.manage"), language, roles: [{ id: "r0", name: "Owner", is_system: true }] }, async (request, url) => {
      if (/^\/api\/clients\/c[12]\/$/.test(url.pathname)) return Response.json({ ...CLIENT, ...(url.pathname.includes("c2") ? { id: "c2", name: "Client B" } : state.client) });
      if (url.pathname === "/api/servers/") return Response.json(page([]));
      if (url.pathname.endsWith("/running/")) return Response.json({ results: [] });
      if (!url.pathname.startsWith("/api/video/")) return undefined;
      if (url.pathname.includes("/c2/")) return Response.json(NEEDS_KEY);
      if (request.method === "GET") return state.read instanceof Response ? state.read.clone() : Response.json(state.read);
      state.read = state.next.read ?? state.read;
      state.client = state.next.client ?? state.client;
      return state.answer();
    });
    return { ...app, state };
  }
  const section = async () => (await screen.findByRole("heading", { name: say("Video library (VStream)"), level: 2 })).closest("section")!;
  const words = async () => ((await section()).textContent ?? "").replace(/[\u2066-\u2069]/g, "");
  const field = () => screen.queryByLabelText(say("The library's key"));
  const press = async (user: ReturnType<typeof userEvent.setup>, name: string) => user.click(await within(await section()).findByRole("button", { name: say(name) }));
  async function sendKey(user: ReturnType<typeof userEvent.setup>) {
    await user.type(await screen.findByLabelText(say("The library's key")), VALUE);
    await press(user, "Send the key");
  }

  it.each([
    ["job_active", { read: BUSY }], ["stale_version", { read: BUSY }],
    ["client_archived", { read: NEEDS_KEY, client: { status: "archived" } }],
    ["not_linked", { read: library(null, { library_id: null }) }],
  ] as [string, Next][])("a key refused with %s: said after the field is gone, and that the key is asked for again", async (code, next) => {
    const user = userEvent.setup();
    const { store } = open(NEEDS_KEY, () => apiError(409, code, { message: `made up: ${VALUE}` }), next);
    await sendKey(user);
    await waitFor(() => expect(field()).toBeNull());
    expect(await words()).toContain(`${say(KEY_NOT_SENT[code]!)} ${say(KEY_ASKED_AGAIN)}`);
    expect(await words()).not.toContain(say("The field was emptied. Paste the key again."));
    expect(document.documentElement.outerHTML + JSON.stringify(store.getState())).not.toContain(VALUE);
  });

  it("while the field is there it stands above it, once", async () => {
    const user = userEvent.setup();
    open(NEEDS_KEY, () => apiError(409, "stale_version"), {});
    await sendKey(user);
    const said = await screen.findByText((_text, element) => element?.getAttribute("role") === "alert" && (element.textContent ?? "").includes(say(KEY_NOT_SENT.stale_version!)));
    expect(said).toHaveTextContent(say("The field was emptied. Paste the key again."));
    expect(said.closest("form")).toBeNull();
    expect(said.compareDocumentPosition(field()!) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  });

  it("it goes with the next request, and never stands at another client", async () => {
    const user = userEvent.setup();
    const { router, state } = open(NEEDS_KEY, () => apiError(409, "job_active"), {});
    const text = say(KEY_NOT_SENT.job_active!);
    await sendKey(user);
    await waitFor(async () => expect(await words()).toContain(text));
    await act(() => router.navigate("/clients/c2?tab=platform"));
    expect(await screen.findByRole("heading", { name: "Client B", level: 1 })).toBeVisible();
    expect(await words()).not.toContain(text);
    await act(() => router.navigate("/clients/c1?tab=platform"));
    await sendKey(user);
    await waitFor(async () => expect(await words()).toContain(text));
    let answer: (response: Response) => void = () => {};
    state.answer = () => new Promise((resolve) => { answer = resolve; });
    await press(user, "Check settings");
    await waitFor(async () => expect(await words()).not.toContain(text)); // at the press, before any answer
    await act(async () => answer(Response.json(NEEDS_KEY, { status: 202 })));
  });

  it.each([["no network", () => Promise.reject(new TypeError("Failed to fetch"))], ["a fault of the server", () => apiError(502, "bad_gateway")]] as [string, () => Response | Promise<Response>][])("the answer to a key lost by %s: still not sure after the field is gone", async (_case, answer) => {
    const user = userEvent.setup();
    open(NEEDS_KEY, answer, { read: BUSY });
    await sendKey(user);
    await waitFor(() => expect(field()).toBeNull());
    await waitFor(async () => expect(await words()).toContain(`${say(KEY_UNSURE)} ${say(KEY_ASKED_AGAIN)}`));
  });

  it("the answer to a key lost, and the field is there again: still not sure, never that it was not sent", async () => {
    const user = userEvent.setup();
    open(NEEDS_KEY, () => apiError(502, "bad_gateway"), {});
    await sendKey(user);
    await waitFor(async () => expect(await words()).toContain(`${say(KEY_UNSURE)} ${say("The field was emptied. Paste the key again.")}`));
  });

  it("the answer to a key lost, and the request it may have started has ended: the steps say it", async () => {
    const user = userEvent.setup();
    open(NEEDS_KEY, () => apiError(502, "bad_gateway"), { read: { ...DONE, job: { ...DONE.job!, id: "j2" } } });
    await sendKey(user);
    await waitFor(async () => expect(await words()).toContain(say("Test message asked for")));
    expect(await words()).not.toContain(say(KEY_UNSURE));
  });

  const FOUND = library({ action: "create", state: "failed", failure_code: "library_exists", library_id: OTHER, steps: undefined }, { library_id: null, connection: null });
  it.each([
    ["Set up the library", library(null, { library_id: null }), "job_active"],
    ["Finish the setup", library({ steps: steps("waiting", "not_deployed") }), "job_active"],
    ["Apply settings", DONE, "job_active"],
    ["I deleted the old key", { ...DONE, old_key: { last4: "a1B2", since: AT } }, "no_old_key"],
    ["Link this library", FOUND, "already_linked"],
  ] as [string, VideoLibrary, string][])("%s refused: said after the button is gone or off, and after a read that failed", async (name, first, code) => {
    const user = userEvent.setup();
    const { state } = open(first, () => apiError(409, code), { read: code === "no_old_key" ? DONE : BUSY });
    await press(user, name);
    await waitFor(async () => expect(within(await section()).queryAllByRole("button", { name: say(name) }).filter((one) => !(one as HTMLButtonElement).disabled)).toEqual([]));
    expect(await words()).toContain(say(REFUSAL_TEXT[code]!));
    expect(state.read).not.toBe(first);
  });

  it.each(["Set up the library", "Send the key"])("%s refused, and the read after it fails: the refusal stands beside that", async (name) => {
    const user = userEvent.setup();
    open(name === "Send the key" ? NEEDS_KEY : library(null, { library_id: null }), () => apiError(409, "job_active"), { read: apiError(500, "server_error") });
    if (name === "Send the key") await sendKey(user);
    else await press(user, name);
    expect(await within(await section()).findByRole("button", { name: say("Try again") })).toBeVisible();
    expect(await words()).toContain(say(name === "Send the key" ? KEY_NOT_SENT.job_active! : REFUSAL_TEXT.job_active!));
  });

  it("Make a new key refused: said in the card, not in a question that can go away", async () => {
    const user = userEvent.setup();
    open(DONE, () => apiError(409, "job_active"), { read: BUSY });
    await user.click(await screen.findByRole("button", { name: say("More actions") }));
    await user.click(await screen.findByRole("menuitem", { name: say("Make a new key") }));
    await user.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: say("Make a new key") }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    expect(await words()).toContain(say(REFUSAL_TEXT.job_active!));
  });
});
