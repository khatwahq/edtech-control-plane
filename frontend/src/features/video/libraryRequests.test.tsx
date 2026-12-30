import { act, configure, screen, waitFor, within } from "@testing-library/react";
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
    expect(await start()).toBeDisabled(); // the old answer is on the page, the new one on its way
    await user.click(await start());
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
