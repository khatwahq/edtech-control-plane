import { act, configure, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { BOARD_AR } from "@/i18n/designBoards";
import { apiError, meWith, page } from "@/test/api";
import { renderApp } from "@/test/renderApp";

import type { LibraryJob, VideoLibrary } from "./videoApi";

configure({ asyncUtilTimeout: 5000 });

const VALUE = "made-up-value-for-this-test-7731"; // no real key looks like this
const CLIENT = { id: "c1", name: "Client A", slug: "client-a", kind: "customer", stage: "uat", status: "active", support_policy: "stop", support_until: null, contract_start: null, contract_end: null, notes: "", domain: "a.example.test", version: 1,
  pinned_release: null, pinned_release_tag: null, pin_attention: null, update_eligibility: { allowed: true, reason: "support_active" }, created_at: "2026-12-02T10:00:00Z", updated_at: "2026-12-02T10:00:00Z", contacts: [] };
const AT = "2026-12-30T10:00:00Z";
const LIBRARY = "11111111-1111-4111-8111-111111111111";
const NONE: VideoLibrary = { library_version: 0, library_id: null, connection: null, old_key: null, job: null };
const job = (extra: Partial<LibraryJob>): LibraryJob => ({ id: "j1", action: "setup", state: "running", failure_code: "", library_name: "client-a", domains: [], library_id: LIBRARY, settings_before: [], settings: [], created_at: AT, finished_at: null, ...extra });
const ASKS: VideoLibrary = { ...NONE, library_version: 4, library_id: LIBRARY, job: job({ state: "done", finished_at: AT, needs: "library_key", steps: [
  { name: "create", state: "done", failure_code: "", at: AT }, { name: "settings", state: "done", failure_code: "", at: AT }, { name: "server", state: "waiting", failure_code: "", at: null }, { name: "test", state: "waiting", failure_code: "", at: null }] }) };

/** `read` and `write` answer the library's own requests; the code is asked for until it was given. */
function open({ read, write, asksCode = true, language = "en" }: { read: () => Response | Promise<Response>; write: (body: string) => Response | Promise<Response>; asksCode?: boolean; language?: "en" | "ar" }) {
  const sent: string[] = [], tried: string[] = [];
  let proven = !asksCode;
  const app = renderApp("/clients/c1?tab=platform", { ...meWith("clients.view", "servers.view", "video.view", "video.manage"), language, roles: [{ id: "r0", name: "Owner", is_system: true }] }, async (request, url) => {
    if (url.pathname === "/api/clients/c1/") return Response.json(CLIENT);
    if (url.pathname === "/api/servers/") return Response.json(page([]));
    if (url.pathname === "/api/clients/c1/running/") return Response.json({ results: [] });
    if (url.pathname === "/api/auth/step-up/") { proven = true; return new Response(null, { status: 204 }); }
    if (!url.pathname.startsWith("/api/video/")) return undefined;
    if (request.method === "GET") return read();
    tried.push(url.pathname);
    if (!proven) return apiError(403, "step_up_required", { purpose: "video.client" });
    const body = await request.text();
    sent.push(body);
    return write(body);
  });
  const go = (path: string) => act(() => app.router.navigate(path));
  return { ...app, sent, tried, leave: () => go("/clients/c1?tab=overview"), comeBack: () => go("/clients/c1?tab=platform") };
}
function later<T>() {
  let settle!: (value: T) => void;
  const promise = new Promise<T>((resolve) => { settle = resolve; });
  return { promise, settle };
}
const start = () => screen.findByRole("button", { name: "Set up the library" });

describe("a request about the library, and leaving its page", () => {
  it("one that is on its way is still on its way after the page was left and opened again: no second one", async () => {
    const user = userEvent.setup();
    const answer = later<Response>();
    let library = NONE;
    const app = open({ read: () => Response.json(library), write: () => answer.promise, asksCode: false });
    await user.click(await start());
    await waitFor(() => expect(app.sent).toHaveLength(1));
    await app.leave();
    await waitFor(() => expect(screen.queryByRole("button", { name: "Set up the library" })).toBeNull());
    await app.comeBack();
    expect(await start()).toBeDisabled();
    await act(async () => { await new Promise((resolve) => setTimeout(resolve, 50)); }); // also after the page read again
    expect(await start()).toBeDisabled();
    await user.click(await start());
    expect(app.sent).toHaveLength(1);
    library = { ...NONE, library_version: 1, library_id: LIBRARY, job: job({ steps: [] }) };
    await act(async () => answer.settle(Response.json(library, { status: 202 })));
    expect(await screen.findByText(/This page follows it/)).toBeVisible();
    expect(app.sent).toHaveLength(1);
  });

  it("one whose answer was lost meanwhile: the button waits for a fresh read, as the server may have taken it", async () => {
    const user = userEvent.setup();
    const answer = later<Response>();
    let next: () => Response | Promise<Response> = () => Response.json(NONE);
    const app = open({ read: () => next(), write: () => answer.promise, asksCode: false });
    await user.click(await start());
    await waitFor(() => expect(app.sent).toHaveLength(1));
    await app.leave();
    const read = later<Response>();
    next = () => read.promise;
    await act(async () => answer.settle(apiError(500, "server_error")));
    await app.comeBack();
    expect(await screen.findByText("It is not known whether it was sent. Reading again…")).toBeVisible();
    expect(screen.queryByRole("button", { name: "Set up the library" })).toBeNull();
    expect(app.sent).toHaveLength(1);
    await act(async () => read.settle(Response.json(NONE)));
    await waitFor(async () => expect(await start()).toBeEnabled()); // a read that shows nothing under way gives it back
  });

  it("the key too: while it is on its way there is no second one, and only that is in the store", async () => {
    const user = userEvent.setup();
    const answer = later<Response>();
    const app = open({ read: () => Response.json(ASKS), write: () => answer.promise, asksCode: false });
    await user.type(await screen.findByLabelText("The library's key"), VALUE);
    await user.click(screen.getByRole("button", { name: "Send the key" }));
    await waitFor(() => expect(app.sent).toHaveLength(1));
    await app.leave();
    await app.comeBack();
    expect(await screen.findByRole("button", { name: "Send the key" })).toBeDisabled();
    expect(JSON.stringify(app.store.getState())).not.toContain(VALUE);
    await act(async () => answer.settle(Response.json(ASKS, { status: 202 })));
    await waitFor(() => expect(JSON.stringify(app.store.getState())).not.toContain("sendLibraryKey"));
  });

  /** Presses the button of either kind; `label` is the button's name. */
  const KINDS = [["the setup", NONE, "Set up the library"], ["the key", ASKS, "Send the key"]] as [string, VideoLibrary, string][];
  async function press(user: ReturnType<typeof userEvent.setup>, label: string) {
    if (label === "Send the key") await user.type(await screen.findByLabelText("The library's key"), VALUE);
    await user.click(await screen.findByRole("button", { name: label }));
  }
  const tick = () => act(async () => { await new Promise((resolve) => setTimeout(resolve, 50)); });

  it.each(KINDS)("%s, accepted while the page that came back still reads: only a read that began after the answer gives the button back", async (_kind, library, label) => {
    const user = userEvent.setup();
    const answer = later<Response>();
    const reads: ReturnType<typeof later<Response>>[] = [];
    let slow = false;
    const app = open({ read: () => { if (!slow) return Response.json(library); const one = later<Response>(); reads.push(one); return one.promise; }, write: () => answer.promise, asksCode: false });
    await press(user, label);
    await waitFor(() => expect(app.sent).toHaveLength(1));
    await app.leave();
    slow = true;
    await app.comeBack();
    await waitFor(() => expect(reads).toHaveLength(1)); // it began before the answer
    await act(async () => answer.settle(Response.json({}, { status: 202 })));
    await tick();
    expect(await screen.findByRole("button", { name: label })).toBeDisabled();
    await act(async () => reads[0]!.settle(Response.json(library))); // so it may not know of the request
    await waitFor(() => expect(reads).toHaveLength(2));
    expect(screen.getByRole("button", { name: label })).toBeDisabled();
    await user.click(screen.getByRole("button", { name: label }));
    if (label === "Send the key") fireEvent.submit(screen.getByLabelText("The library's key").closest("form")!);
    expect(app.sent).toHaveLength(1);
    expect(JSON.stringify(app.store.getState())).not.toContain(VALUE);
    await act(async () => reads[1]!.settle(Response.json(library)));
    await waitFor(() => expect(screen.getByRole("button", { name: label })).toBeEnabled());
    expect(app.sent).toHaveLength(1);
  });

  it.each(KINDS)("%s, pressed twice before the page is drawn again: one request", async (_kind, library, label) => {
    const app = open({ read: () => Response.json(library), write: () => new Promise(() => {}), asksCode: false });
    const button = await screen.findByRole("button", { name: label });
    const field = screen.queryByLabelText("The library's key");
    act(() => {
      for (let time = 0; time < 2; time += 1) {
        if (field) { fireEvent.change(field, { target: { value: VALUE } }); fireEvent.submit(field.closest("form")!); } else fireEvent.click(button);
      }
    });
    await tick();
    expect(app.sent).toHaveLength(1);
    expect(app.tried).toHaveLength(1);
  });

  it.each(KINDS.flatMap(([kind, library, label]) => [["a 500", () => apiError(500, "server_error")], ["no network", () => Promise.reject(new TypeError("Failed to fetch"))]].map(([how, lost]) => [kind, how, library, label, lost] as [string, string, VideoLibrary, string, () => Response | Promise<Response>])))(
    "%s, its answer lost (%s): it reads first and says so; a failed read offers to read, never to send", async (_kind, _how, library, label, lost) => {
      const user = userEvent.setup();
      let read: () => Response | Promise<Response> = () => Response.json(library);
      const app = open({ read: () => read(), write: () => lost(), asksCode: false });
      await screen.findByRole("button", { name: label });
      const first = later<Response>();
      read = () => first.promise;
      await press(user, label);
      expect(await screen.findByText("It is not known whether it was sent. Reading again…")).toBeVisible();
      expect(screen.getByRole("button", { name: label })).toBeDisabled();
      expect(screen.queryByText(/Paste the key again/)).toBeNull();
      await act(async () => first.settle(apiError(500, "server_error")));
      expect(await screen.findByText("It is not known whether it was sent, and the library could not be read again.")).toBeVisible();
      expect(screen.queryByRole("button", { name: label })).toBeNull();
      const second = later<Response>();
      read = () => second.promise;
      await user.click(screen.getByRole("button", { name: "Read again" }));
      expect(await screen.findByText("It is not known whether it was sent. Reading again…")).toBeVisible();
      expect(screen.queryByRole("button", { name: "Read again" })).toBeNull();
      const again = screen.queryByRole("button", { name: label });
      if (again) expect(again).toBeDisabled();
      await act(async () => second.settle(Response.json(library)));
      await waitFor(() => expect(screen.getByRole("button", { name: label })).toBeEnabled());
      expect(screen.queryByText(/It is not known whether it was sent/)).toBeNull();
      expect(app.sent).toHaveLength(1);
      expect(JSON.stringify(app.store.getState())).not.toContain(VALUE);
    });

  it("a lost answer whose read shows the work under way: the page follows it, with no failure and no button", async () => {
    const user = userEvent.setup();
    let library = NONE;
    const app = open({ read: () => Response.json(library), write: () => { library = { ...NONE, library_version: 1, library_id: LIBRARY, job: job({ steps: [] }) }; return apiError(500, "server_error", { message: "made up: the server failed" }); }, asksCode: false });
    await user.click(await start());
    expect(await screen.findByText(/This page follows it/)).toBeVisible();
    expect(screen.queryByText("made up: the server failed")).toBeNull();
    expect(screen.queryByText(/It is not known/)).toBeNull();
    expect(screen.queryByRole("button", { name: "Set up the library" })).toBeNull();
    expect(app.sent).toHaveLength(1);
  });

  it("a lost answer whose read shows nothing new: the failure is said beside the button, once it is back", async () => {
    const user = userEvent.setup();
    const app = open({ read: () => Response.json(NONE), write: () => apiError(500, "something_new", { message: "made up: the server failed" }), asksCode: false });
    await user.click(await start());
    expect(await screen.findByText("made up: the server failed")).toBeVisible();
    expect(await start()).toBeEnabled();
    expect(app.sent).toHaveLength(1);
  });

  it("a new key whose answer was lost: its question closes, and the card reads first", async () => {
    const user = userEvent.setup();
    const connected: VideoLibrary = { ...ASKS, connection: { connected_at: AT, key_last4: "ab12", key_set_at: AT, servers: [] }, job: null };
    let read: () => Response | Promise<Response> = () => Response.json(connected);
    const app = open({ read: () => read(), write: () => apiError(500, "server_error"), asksCode: false });
    await user.click(await screen.findByRole("button", { name: "More actions" }));
    await user.click(await screen.findByRole("menuitem", { name: "Make a new key" }));
    const slow = later<Response>();
    read = () => slow.promise;
    await user.click(within(await screen.findByRole("alertdialog")).getByRole("button", { name: "Make a new key" }));
    expect(await screen.findByText("It is not known whether it was sent. Reading again…")).toBeVisible();
    await waitFor(() => expect(screen.queryByRole("alertdialog")).toBeNull());
    await act(async () => slow.settle(Response.json(connected)));
    await waitFor(() => expect(screen.queryByText(/It is not known/)).toBeNull());
    expect(app.sent).toHaveLength(1);
  });

  it("a refusal is an answer: said at once, and the button is there again without another read", async () => {
    const user = userEvent.setup();
    let reads = 0;
    const app = open({ read: () => { reads += 1; return Response.json(NONE); }, write: () => apiError(409, "something_new", { message: "made up: refused" }), asksCode: false });
    await start();
    const before = reads;
    await user.click(await start());
    expect(await screen.findByText("made up: refused")).toBeVisible();
    expect(await start()).toBeEnabled();
    expect(reads).toBe(before);
    expect(app.sent).toHaveLength(1);
  });

  it.each(["the key", "the setup"])("while the code is asked for, leaving the page cancels it: %s is not sent, and no question stays", async (what) => {
    const user = userEvent.setup();
    const app = open({ read: () => Response.json(what === "the key" ? ASKS : NONE), write: () => Response.json({}, { status: 202 }) });
    if (what === "the key") {
      await user.type(await screen.findByLabelText("The library's key"), VALUE);
      await user.click(screen.getByRole("button", { name: "Send the key" }));
    } else await user.click(await start());
    expect(await screen.findByRole("dialog", { name: "Confirm it is you" })).toBeVisible();
    await app.leave();
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    await act(async () => {});
    expect(app.sent).toEqual([]);
    expect(app.tried).toHaveLength(1); // the first try, which the server refused for want of a code
    await app.comeBack();
    await waitFor(() => expect(screen.getByRole("button", { name: what === "the key" ? "Send the key" : "Set up the library" })).toBeEnabled());
  });

  it("no code is asked for when the page was left before the server said that it needs one", async () => {
    const user = userEvent.setup();
    const held = later<Response>();
    const app = renderApp("/clients/c1?tab=platform", { ...meWith("clients.view", "servers.view", "video.view", "video.manage") }, (request, url) => {
      if (url.pathname === "/api/clients/c1/") return Response.json(CLIENT);
      if (url.pathname === "/api/servers/") return Response.json(page([]));
      if (url.pathname.startsWith("/api/video/")) return request.method === "GET" ? Response.json(NONE) : held.promise;
      return undefined;
    });
    await user.click(await start());
    await act(() => app.router.navigate("/clients/c1?tab=overview"));
    await act(async () => held.settle(apiError(403, "step_up_required", { purpose: "video.client" })));
    await act(async () => {});
    expect(screen.queryByRole("dialog")).toBeNull();
  });
});

describe("the key's field", () => {
  it.each(["en", "ar"] as const)("(%s) spaces alone are nothing: nothing is sent, and it says what is missing", async (language) => {
    const say = (text: string) => (language === "ar" ? BOARD_AR[text]! : text);
    const user = userEvent.setup();
    const app = open({ read: () => Response.json(ASKS), write: () => Response.json({}, { status: 202 }), language });
    const field = await screen.findByLabelText(say("The library's key"));
    await user.type(field, "   ");
    await user.click(screen.getByRole("button", { name: say("Send the key") }));
    expect(await screen.findByText(say("The field was empty, so nothing was sent. Paste the library's key first."))).toHaveAttribute("role", "alert");
    expect(app.tried).toEqual([]);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(field).toHaveFocus();
    expect(field).toHaveValue("");
  });

  it("a pasted key loses the spaces and the line end around it, and nothing inside", async () => {
    const user = userEvent.setup();
    const app = open({ read: () => Response.json(ASKS), write: () => Response.json({}, { status: 202 }) });
    await user.click(await screen.findByLabelText("The library's key"));
    await user.paste(`  \t${VALUE} \n`);
    await user.click(screen.getByRole("button", { name: "Send the key" }));
    const ask = within(await screen.findByRole("dialog"));
    await user.type(ask.getByRole("textbox"), "135790");
    await user.click(ask.getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(app.sent).toEqual([JSON.stringify({ version: 4, library_key: VALUE })]));
  });
});
