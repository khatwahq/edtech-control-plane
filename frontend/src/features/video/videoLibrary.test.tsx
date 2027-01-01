import { act, cleanup, configure, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { BOARD_AR } from "@/i18n/designBoards";
import { apiError, meWith, page, requestsOf } from "@/test/api";
import { readSources } from "@/test/files";
import { renderApp } from "@/test/renderApp";

import { ALL_TEXTS, CONTROL_TEXT, FAILURE_TEXT, OPTION_TEXT, SITE_MAY_BE_DOWN, WAITING_TEXT, differingOptions, domainProblem } from "./libraryCodes";
import type { LibraryJob, LibrarySetting, LibraryStep, LibraryStepName, LibraryStepState, VideoLibrary } from "./videoApi";

// the first render of a file pays the module transform: give the waits room on a busy machine
configure({ asyncUtilTimeout: 5000 });

const CLIENT = {
  id: "c1", name: "Client A", slug: "client-a", kind: "customer", stage: "uat", status: "active", support_policy: "stop",
  support_until: null, contract_start: null, contract_end: null, notes: "", domain: "a.example.test", version: 1,
  pinned_release: null, pinned_release_tag: null, pin_attention: null, update_eligibility: { allowed: true, reason: "support_active" },
  created_at: "2026-12-02T10:00:00Z", updated_at: "2026-12-02T10:00:00Z", contacts: [],
};
const LIBRARY = "11111111-1111-4111-8111-111111111111";
const NONE: VideoLibrary = { library_version: 0, library_id: null, connection: null, old_key: null, job: null };
const LINKED: VideoLibrary = { ...NONE, library_version: 1, library_id: LIBRARY };
const AT = "2026-12-30T10:00:00Z";
const CONNECTED: VideoLibrary = { ...LINKED, connection: { connected_at: AT, key_last4: "x7Qp", key_set_at: AT, servers: [{ server: "s1", label: "web-1", set_at: AT }] } };
const job = (extra: Partial<LibraryJob> = {}): LibraryJob => ({
  id: "j1", action: "create", state: "done", failure_code: "", library_name: "client-a", domains: ["a.example.test"], library_id: LIBRARY,
  settings_before: [], settings: [], created_at: "2026-12-30T10:00:00Z", finished_at: "2026-12-30T10:01:00Z", ...extra,
});
const setting = (extra: Partial<LibrarySetting>): LibrarySetting => ({ name: "basic_drm_enabled", group: "drm", wanted: true, found: true, state: "same", applied: false, ...extra });

const GUARDED = ["require_signed_urls", "allowed_domains_enabled", "allowed_domains"].map((name) => setting({ name, group: "protection", applied: true }));

/** The four steps in order, by their states; `over` has more about one of them. */
function STEPS(...args: [LibraryStepState, LibraryStepState, LibraryStepState, LibraryStepState, Partial<Record<LibraryStepName, Partial<LibraryStep>>>?]): LibraryStep[] {
  const over = args[4] ?? {};
  return (["create", "settings", "server", "test"] as const).map((name, index) => ({ name, state: args[index] as LibraryStepState, failure_code: "", at: args[index] === "waiting" ? null : AT, ...over[name] }));
}
interface Sent { method: string; path: string; body: unknown }
/** `answers` are the reads in order, the last one again and again. */
function serve(answers: (VideoLibrary | Response)[], { client = {}, write }: { client?: object; write?: (sent: Sent) => Response } = {}) {
  const sent: Sent[] = [];
  let read = 0, proven = false;
  const handler = async (request: Request, url: URL) => {
    if (url.pathname === "/api/clients/c1/") return Response.json({ ...CLIENT, ...client });
    if (url.pathname === "/api/servers/") return Response.json(page([]));
    if (url.pathname === "/api/clients/c1/running/") return Response.json({ results: [] });
    if (url.pathname === "/api/auth/step-up/") { proven = true; return new Response(null, { status: 204 }); }
    if (!url.pathname.startsWith("/api/video/")) return undefined;
    if (request.method === "GET") {
      const answer = answers[Math.min(read++, answers.length - 1)]!;
      return answer instanceof Response ? answer.clone() : Response.json(answer);
    }
    if (!url.pathname.endsWith("/check/") && !proven) return apiError(403, "step_up_required", { purpose: "video.client" });
    const one = { method: request.method, path: url.pathname.replace("/api/video/clients/c1/library/", ""), body: await request.json() as unknown };
    sent.push(one);
    return write?.(one) ?? Response.json(NONE, { status: 202 });
  };
  return { handler, sent };
}
const VIEW = ["clients.view", "servers.view", "video.view"];
const MANAGE = [...VIEW, "video.manage"];
const open = (served: ReturnType<typeof serve>, keys = MANAGE, language: "en" | "ar" = "en") =>
  renderApp("/clients/c1?tab=platform", { ...meWith(...keys), language }, served.handler);
const card = async (name = "Video library (VStream)") => within((await screen.findByRole("heading", { name, level: 2 })).closest("section")!);
async function confirm(user: ReturnType<typeof userEvent.setup>) {
  const dialog = within(await screen.findByRole("dialog", { name: "Confirm it is you" }));
  expect(dialog.getByText(/Change a client's video library/)).toBeVisible();
  await user.type(dialog.getByLabelText("Authenticator code"), "135790");
  await user.click(dialog.getByRole("button", { name: "Confirm" }));
}

describe("The client's video library: who sees it", () => {
  it("asks for nothing without video.view", async () => {
    const { fetch } = open(serve([NONE]), ["clients.view", "servers.view"]);
    expect(await screen.findByRole("heading", { name: "Data and video" })).toBeVisible();
    expect(requestsOf(fetch).filter((line) => line.includes("/api/video/"))).toEqual([]);
    expect(screen.queryByText("Video library (VStream)")).toBeNull();
  });

  it("is not there while the API answers 404, and says so when the read fails", async () => {
    const { fetch } = open(serve([apiError(404, "not_found")]));
    await waitFor(() => expect(requestsOf(fetch)).toContain("GET /api/video/clients/c1/library/job/"));
    expect(await screen.findByRole("heading", { name: "Data and video" })).toBeVisible();
    expect(screen.queryByText("Video library (VStream)")).toBeNull();
  });

  it("a failed read says so, with Try again", async () => {
    open(serve([apiError(500, "server_error")]));
    expect((await card()).getByRole("button", { name: "Try again" })).toBeVisible();
  });

  it("someone with video.view alone gets the Platform tab with this card only, and asks nothing they may not read", async () => {
    const { fetch } = open(serve([LINKED]), ["clients.view", "video.view"]);
    expect((await card()).getByText("Linked")).toBeVisible();
    expect(screen.getByRole("tab", { name: "Platform" })).toHaveAttribute("aria-selected", "true");
    for (const name of ["Servers", "Domain and deploy", "Data and video", "Pinned release", "Deployments"]) expect(screen.queryByRole("heading", { name })).toBeNull();
    const asked = requestsOf(fetch);
    expect(asked.filter((line) => /\/api\/(servers|releases|monitoring)|\/(running|deployments)\//.test(line))).toEqual([]);
  });

  it("someone with video.view alone has no empty Platform tab while the switch is off", async () => {
    open(serve([apiError(404, "not_found")]), ["clients.view", "video.view"]);
    expect(await screen.findByRole("tab", { name: "Overview" })).toBeVisible();
    await waitFor(() => expect(screen.queryByRole("tab", { name: "Platform" })).toBeNull());
    expect(screen.getByRole("tab", { name: "Overview" })).toHaveAttribute("aria-selected", "true");
  });

  it.each([[["features.manage"], true], [["features.sign"], true], [[], false]] as [string[], boolean][])("with %j the link to Features is there: %s", async (more, there) => {
    open(serve([CONNECTED]), [...MANAGE, ...more]);
    expect((await card()).queryAllByRole("link", { name: /Features/ })).toHaveLength(there ? 1 : 0);
  });

  it.each([["a viewer", VIEW, {}], ["an archived client", MANAGE, { status: "archived" }]])("reads only for %s", async (_who, keys, client) => {
    open(serve([LINKED], { client }), keys);
    const box = await card();
    expect(box.getByText("Linked")).toBeVisible();
    expect(box.queryAllByRole("button")).toEqual([]);
  });
});

describe("The client's video library: its steps", () => {
  it("one button starts all of it, with a fresh code and the version read, then the page follows to the end", async () => {
    const user = userEvent.setup();
    const setup = (state: LibraryJob["state"], steps: LibraryStep[]) => job({ action: "setup", state, finished_at: state === "done" ? AT : null, steps });
    const served = serve([
      { ...NONE, library_version: 3 },
      { ...LINKED, library_version: 4, job: setup("running", STEPS("done", "running", "waiting", "waiting")) },
      { ...CONNECTED, library_version: 4, job: setup("done", STEPS("done", "done", "done", "done")) },
    ]);
    open(served);
    const box = await card();
    expect(box.getAllByRole("heading", { level: 3 }).map((item) => item.textContent)).toEqual(["Create the library", "Write its settings", "Connect the server", "Test message"]);
    expect(box.getAllByRole("button").map((item) => item.textContent)).toEqual(["Set up the library"]);
    await user.click(box.getByRole("button", { name: "Set up the library" }));
    await confirm(user);
    expect(await box.findByText("Running")).toBeVisible();
    expect(served.sent).toEqual([{ method: "POST", path: "setup/", body: { version: 3 } }]);
    expect(box.queryByRole("button", { name: /Set up|Finish|Try again/ })).toBeNull(); // nothing to press while it runs
    expect(await box.findByText("Test message asked for", undefined, { timeout: 9000 })).toBeVisible(); // read again by itself
    expect(box.queryByRole("button", { name: /Set up|Finish|Try again/ })).toBeNull();
  }, 20_000);

  it.each([
    ["linked by hand, never read", job({ state: "failed", failure_code: "library_exists" }), /were not checked yet/],
    ["read as right", job({ action: "check", settings: GUARDED }), /^VStream showed it protected/],
    ["read as different", job({ action: "check", settings: [...GUARDED.slice(1), { ...GUARDED[0]!, state: "differs", found: false }] }), /showed different protection settings/],
    ["read in part", job({ action: "check", settings: GUARDED.slice(1) }), /were not checked yet/],
    ["read of another library", job({ action: "check", settings: GUARDED, library_id: "22222222-2222-4222-8222-222222222222" }), /were not checked yet/],
  ])("says that the library is protected only when that was read: %s", async (_case, newest, text) => {
    open(serve([{ ...LINKED, job: newest }]));
    const box = await card();
    expect(box.getByText(text)).toBeVisible();
    expect(box.queryByText(/^The panel makes it at VStream/)).toBeNull();
  });

  it("a check needs no code; the setup and apply do", async () => {
    const user = userEvent.setup();
    const served = serve([LINKED, { ...LINKED, job: job({ action: "check" }) }]);
    open(served);
    const box = await card();
    await user.click(box.getByRole("button", { name: "Check settings" }));
    await waitFor(() => expect(served.sent).toEqual([{ method: "POST", path: "check/", body: { version: 1 } }]));
    expect(screen.queryByRole("dialog")).toBeNull();
    await waitFor(() => expect(box.getByRole("button", { name: "Finish the setup" })).toBeEnabled());
    await user.click(box.getByRole("button", { name: "Finish the setup" }));
    await confirm(user);
    await waitFor(() => expect(served.sent.at(-1)).toEqual({ method: "POST", path: "setup/", body: { version: 1 } }));
  });

  it.each([["check/", "Check settings", [LINKED]], ["", "Link this library", [{ ...NONE, job: job({ state: "failed", failure_code: "library_exists" }) }]]] as [string, string, VideoLibrary[]][])(
    "once %j is accepted, nothing can be pressed again until the page has read it", async (path, name, [before]) => {
      const user = userEvent.setup();
      let answer = () => {};
      const served = serve([before!]);
      let reads = 0;
      const held = { ...served, handler: async (request: Request, url: URL) => {
        if (request.method === "GET" && url.pathname.endsWith("/library/job/") && ++reads === 2) {
          await new Promise<void>((done) => { answer = done; });
          return Response.json({ ...LINKED, job: job({ id: "j2", action: "check" }) });
        }
        return served.handler(request, url);
      } };
      open(held);
      const box = await card();
      await user.click(box.getByRole("button", { name }));
      if (path === "") await confirm(user);
      await waitFor(() => expect(reads).toBe(2)); // accepted, and the read is under way
      expect(box.getByRole("button", { name })).toBeDisabled();
      await user.click(box.getByRole("button", { name }));
      expect(served.sent).toHaveLength(1);
      answer();
      await waitFor(() => expect(box.getByRole("button", { name: "Check settings" })).toBeEnabled());
    });

  it("a refusal stays with its own client", async () => {
    const user = userEvent.setup();
    const served = serve([LINKED], { write: () => apiError(409, "job_active") });
    const { router } = open({ ...served, handler: async (request, url) => {
      if (url.pathname === "/api/clients/c2/") return Response.json({ ...CLIENT, id: "c2", name: "Client B" });
      if (url.pathname === "/api/video/clients/c2/library/job/") return Response.json(LINKED);
      return served.handler(request, url);
    } });
    const go = async (id: string, name: string) => {
      await act(() => router.navigate(`/clients/${id}?tab=platform`));
      expect(await screen.findByRole("heading", { name, level: 1 })).toBeVisible();
      return card();
    };
    await go("c2", "Client B"); // both are read before: nothing is loading when the page moves between them
    const box = await go("c1", "Client A");
    const refusal = "A request about this library is already under way.";
    await user.click(box.getByRole("button", { name: "Check settings" }));
    expect(await box.findByText(refusal)).toBeVisible();
    await go("c2", "Client B");
    expect(screen.queryByText(refusal)).toBeNull();
  });

  it("says the test message was asked for, never that it arrived", async () => {
    open(serve([CONNECTED]));
    const box = await card();
    expect(box.getByText("Test message asked for")).toBeVisible();
    expect(box.getByText(/does not say that the message arrived/)).toBeVisible();
  });

  it.each([["", "Record the client's main domain first."], ["www.a.example.test", "The client's domain must be the main one, without www., api. or dashboard."]])("with the domain %j asks for the main one, and offers no request", async (domain, text) => {
    open(serve([NONE], { client: { domain } }));
    const box = await card();
    expect(box.getByText(text)).toBeVisible();
    expect(box.queryAllByRole("button")).toEqual([]);
  });
});

describe("The client's video library: linked, but without a usable domain", () => {
  it("still says that it is linked, and offers no request", async () => {
    open(serve([LINKED], { client: { domain: "www.a.example.test" } }));
    const box = await card();
    expect(box.getByText("Linked")).toBeVisible();
    expect(box.getByText("The client's domain must be the main one, without www., api. or dashboard.")).toBeVisible();
    expect(box.queryAllByRole("button")).toEqual([]);
  });
});

describe("The client's video library: how a request ended", () => {
  it("an unsure create says that pressing again looks for the library first", async () => {
    open(serve([{ ...NONE, job: job({ state: "unknown", failure_code: "network", library_id: null }) }]));
    const box = await card();
    expect(box.getByText("Not sure")).toBeVisible();
    expect(box.getByText(/^The library may have been made\. Press .*: it finds a library that is already there/)).toBeVisible();
    expect(box.queryByText("The panel could not reach VStream.")).toBeNull();
  });

  it("a library that is already there is linked by a person's decision, with a code", async () => {
    const user = userEvent.setup();
    const exists = job({ state: "failed", failure_code: "library_exists" });
    const served = serve([{ ...NONE, job: exists }, { ...LINKED, job: exists }], { write: () => Response.json({}, { status: 201 }) });
    open(served);
    const box = await card();
    expect(box.getByText(LIBRARY)).toBeVisible();
    await user.click(box.getByRole("button", { name: "Link this library" }));
    await confirm(user);
    expect(await box.findByText("Linked")).toBeVisible();
    expect(served.sent).toEqual([{ method: "PUT", path: "", body: { library_id: LIBRARY, version: 0 } }]);
    expect(box.queryByText(/already has a library/)).toBeNull(); // the old request says nothing any more
    expect(box.getByRole("button", { name: "Finish the setup" })).toBeVisible();
  });

  it.each([[404, false], [500, true]])("a running job whose next read answers %i is not asked about again and again", async (status, says) => {
    const running = { ...NONE, job: job({ state: "running", finished_at: null }) };
    const { fetch } = open(serve([running, apiError(status, "server_error")]));
    expect(await (await card()).findByText("Running")).toBeVisible();
    await waitFor(() => expect(screen.queryByText("Running")).toBeNull(), { timeout: 9000 });
    if (says) expect((await card()).getByRole("button", { name: "Try again" })).toBeVisible();
    else expect(screen.queryByText("Video library (VStream)")).toBeNull();
    const reads = () => requestsOf(fetch).filter((line) => line.includes("/library/job/")).length;
    const before = reads();
    await new Promise((done) => setTimeout(done, 6000));
    expect(reads()).toBe(before);
  }, 25_000);

  it("several libraries of that name: none is offered", async () => {
    open(serve([{ ...NONE, job: job({ state: "failed", failure_code: "library_exists", library_id: null }) }]));
    const box = await card();
    expect(box.getByText(/There is more than one with this name/)).toBeVisible();
    expect(box.queryByRole("button", { name: "Link this library" })).toBeNull();
  });

  const ENDS = {
    en: { title: "Video library (VStream)", button: "Finish the setup", apply: "Apply settings", link: "Link this library", right: "Every setting is as it should be" },
    ar: { title: "مكتبة الفيديو (VStream)", button: "كمّل التجهيز", apply: "طبّق الإعدادات", link: "اربط المكتبة دي", right: "كل الإعدادات مظبوطة" },
  };
  const plain = (box: ReturnType<typeof within>, text: RegExp) => box.getByText((_text: string, element: Element | null) => element?.tagName === "P" && text.test((element.textContent ?? "").replace(/[\u2068\u2069]/g, "")));

  it.each([
    ["en", "drm_changed", false, /check them in VStream\. The test message was not sent either\.$/],
    ["en", "drm_changed", null, /check them in VStream\. The test message may have been sent: VStream's answer about it could not be read\.$/],
    ["en", "drm_changed", true, /check them in VStream\.$/],
    ["en", "drm_changed", undefined, /check them in VStream\.$/],
    ["en", "not_applied", false, /look at the list\. The test message was not sent either\. Press Apply settings\. Once the settings are right, press BUTTON: only that asks for a test message\.$/],
    ["en", "not_applied", null, /The test message may have been sent.* press BUTTON: only that asks/],
    ["en", "not_applied", true, /look at the list\. Press Apply settings\. Once the settings are right, press BUTTON: only that/],
    ["en", "test_not_sent", false, /the test message was not sent\. Press BUTTON\.$/],
    ["en", "test_unsure", null, /it may have been sent\. Check it on the client's platform\. If it is not there, press BUTTON\.$/],
    ["ar", "drm_changed", null, /ممكن تكون رسالة التجربة اتبعتت: رد VStream عليها مكانش مفهوم\.$/],
    ["ar", "not_applied", false, /بُص على القايمة\. كمان رسالة التجربة متبعتتش\. دوس «طبّق الإعدادات»\. بعد ما الإعدادات تتظبط، دوس «BUTTON»: ده بس/],
    ["ar", "test_not_sent", false, /رسالة التجربة متبعتتش\. دوس «BUTTON»\.$/],
    ["ar", "test_unsure", null, /فممكن تكون اتبعتت\. .*دوس «BUTTON»\.$/],
  ] as const)("(%s) an older connect that ended with %s, test_sent %s, says what became of each, and names the button that is there", async (language, failure_code, test_sent, text) => {
    const words = ENDS[language];
    open(serve([{ ...LINKED, job: job({ action: "connect", state: "failed", failure_code, ...(test_sent === undefined ? {} : { test_sent }) }) }]), MANAGE, language);
    const box = await card(words.title);
    expect(box.getByRole("button", { name: words.button })).toBeEnabled();
    expect(plain(box, new RegExp(text.source.replace("BUTTON", words.button)))).toBeVisible();
  });

  it.each([
    ["en", /VStream refused the panel's account .* cannot help until the account is fixed on the panel's server\.$/, /press connect/i],
    ["ar", /رفض حساب اللوحة .* قبل ما الحساب يتصلّح على سيرفر اللوحة\.$/, /دوس «/],
  ] as const)("(%s) a refused account is not answered by connecting again", async (language, text, advice) => {
    open(serve([{ ...LINKED, job: job({ action: "connect", state: "failed", failure_code: "test_refused", test_sent: false }) }]), MANAGE, language);
    const box = await card(ENDS[language].title);
    expect(plain(box, text)).toBeVisible();
    expect(box.queryByText(advice)).toBeNull();
  });

  it.each([
    ["en", "library_of_another", /linked to another client in the panel\. No second one was made/],
    ["ar", "library_of_another", /مربوطة بعميل تاني في اللوحة\. معملناش واحدة تانية/],
    ["en", "created_not_linked", /belongs to another client in the panel/],
    ["ar", "created_not_linked", /مربوطة بعميل تاني في اللوحة/],
  ] as const)("(%s) %s: another client's library is not offered, and its settings are not told as this client's", async (language, failure_code, text) => {
    open(serve([{ ...NONE, job: job({ state: "failed", failure_code, library_id: null, settings: GUARDED }) }]), MANAGE, language);
    const box = await card(ENDS[language].title);
    expect(plain(box, text)).toBeVisible();
    expect(box.queryByRole("button", { name: ENDS[language].link })).toBeNull();
    expect(box.queryByText(ENDS[language].right)).toBeNull();
    expect(box.queryByText(/more than one with this name|أكتر من واحدة بالاسم/)).toBeNull();
  });

  it.each([["en", "The work stopped before its end. Press Check settings to try again."], ["ar", "الشغل وقف قبل ما يخلص. دوس «راجع الإعدادات» علشان تجرّب تاني."]] as const)("(%s) a check that was lost says to try again", async (language, text) => {
    open(serve([{ ...LINKED, job: job({ action: "check", state: "failed", failure_code: "worker_lost" }) }]), MANAGE, language);
    expect((await card(ENDS[language].title)).getByText(text)).toBeVisible();
  });

  const failed = (extra: Partial<LibraryJob>) => job({ state: "failed", ...extra });
  const ADVISED: [string, VideoLibrary][] = [
    ["created_not_set_up", { ...LINKED, job: failed({ failure_code: "created_not_set_up" }) }],
    ["test_not_sent", { ...LINKED, job: failed({ action: "connect", failure_code: "test_not_sent", test_sent: false }) }],
    ["test_unsure", { ...LINKED, job: failed({ action: "connect", failure_code: "test_unsure", test_sent: null }) }],
    ["not_applied", { ...LINKED, job: failed({ action: "connect", failure_code: "not_applied", test_sent: false }) }],
    ["too_soon", { ...LINKED, job: failed({ action: "apply", failure_code: "too_soon" }) }],
    ["worker_lost", { ...LINKED, job: failed({ action: "check", failure_code: "worker_lost" }) }],
    ["not_started", { ...LINKED, job: failed({ action: "apply", failure_code: "not_started" }) }],
    ["client_changed", { ...LINKED, job: failed({ action: "apply", failure_code: "client_changed" }) }],
    ["link_changed", { ...LINKED, job: failed({ action: "apply", failure_code: "link_changed" }) }],
    ["an unsure change", { ...LINKED, job: job({ action: "apply", state: "unknown", failure_code: "network" }) }],
    ["an unsure create", { ...NONE, job: job({ state: "unknown", failure_code: "network", library_id: null }) }],
    ["one to link", { ...NONE, job: failed({ failure_code: "library_exists" }) }],
    ["several of the name", { ...NONE, job: failed({ failure_code: "library_exists", library_id: null }) }],
  ];
  const PRESS = { en: /\bpress\b|try again|ask again|then link it|check settings/i, ar: /دوس «|جرّب تاني|اطلبه تاني|وبعدين اربطها|راجع الإعدادات/ };
  const WHO = {
    en: { viewer: "The next step is for someone who may manage clients' video.", archived: "The client is archived, so nothing more can be done here." },
    ar: { viewer: "الخطوة الجاية محتاجة حد معاه صلاحية إدارة فيديو العملاء.", archived: "العميل ده متأرشف، فمفيش حاجة تانية تتعمل هنا." },
  };
  it.each((["en", "ar"] as const).flatMap((language) => ADVISED.map(([name, library]) => [language, name, library] as const)))("(%s) %s: what to press is said only beside the button; without one, who can go on", async (language, _name, library) => {
    for (const who of ["manager", "viewer", "archived"] as const) {
      open(serve([library], { client: who === "archived" ? { status: "archived" } : {} }), who === "viewer" ? VIEW : MANAGE, language);
      const box = await card(ENDS[language].title);
      const text = (box.getByRole("heading", { level: 2 }).closest("section")!.textContent ?? "").replace(/[\u2068\u2069]/g, "");
      if (who === "manager") {
        expect(text).toMatch(PRESS[language]);
        for (const line of Object.values(WHO[language])) expect(text).not.toContain(line);
      } else {
        expect(text).not.toMatch(PRESS[language]);
        expect(box.getByText(WHO[language][who])).toBeVisible();
      }
      cleanup();
    }
  });

  it.each(["en", "ar"] as const)("(%s) with nothing left to press, nobody is sent to anybody; without a usable domain the card asks for that alone", async (language) => {
    open(serve([{ ...LINKED, job: failed({ action: "connect", failure_code: "test_refused", test_sent: false }) }]), VIEW, language);
    await card(ENDS[language].title);
    for (const line of Object.values(WHO[language])) expect(screen.queryByText(line)).toBeNull();
    cleanup();
    open(serve([{ ...LINKED, job: failed({ action: "connect", failure_code: "test_not_sent", test_sent: false }) }], { client: { domain: "" } }), MANAGE, language);
    const box = await card(ENDS[language].title);
    expect((box.getByRole("heading", { level: 2 }).closest("section")!.textContent ?? "").replace(/[\u2068\u2069]/g, "")).not.toMatch(PRESS[language]);
  });

  /** The client is archived by someone else from the moment `archive` is called. */
  function archivable(served: ReturnType<typeof serve>) {
    let archived = false;
    return { archive: () => { archived = true; }, sent: served.sent, handler: async (request: Request, url: URL) =>
      url.pathname === "/api/clients/c1/" ? Response.json({ ...CLIENT, status: archived ? "archived" : "active" }) : served.handler(request, url) };
  }

  it.each([
    ["en", "Check settings", "The client is archived. Nothing was sent.", LINKED],
    ["ar", "راجع الإعدادات", "العميل ده متأرشف. مفيش حاجة اتبعتت.", LINKED],
    ["en", "Link this library", "The client is archived. Nothing was sent.", { ...NONE, job: job({ state: "failed", failure_code: "library_exists" }) }],
  ] as const)("(%s) %s on a client archived meanwhile says so, and the buttons go", async (language, name, text, library) => {
    const user = userEvent.setup();
    const served = archivable(serve([library], { write: () => { served.archive(); return apiError(409, "client_archived"); } }));
    open(served, MANAGE, language);
    const box = await card(ENDS[language].title);
    await user.click(box.getByRole("button", { name }));
    if (name === "Link this library") await confirm(user);
    expect(await box.findByText(text)).toBeVisible();
    await waitFor(() => expect(box.queryAllByRole("button").filter((item) => item.tagName === "BUTTON" && !item.title)).toEqual([]));
  });

  it.each([["en", "The client was archived before it started. Nothing was sent."], ["ar", "العميل اتأرشف قبل ما يبدأ. مفيش حاجة اتبعتت."]] as const)("(%s) a client archived while the request waited: said in words, and the buttons go", async (language, text) => {
    const reads = serve([{ ...LINKED, job: job({ action: "apply", state: "queued", finished_at: null }) }, { ...LINKED, job: job({ action: "apply", state: "failed", failure_code: "client_archived" }) }]);
    const served = archivable(reads);
    const { fetch } = open(served, MANAGE, language);
    const box = await card(ENDS[language].title);
    expect(box.getByRole("button", { name: ENDS[language].apply })).toBeDisabled();
    served.archive();
    expect(await box.findByText(text, undefined, { timeout: 9000 })).toBeVisible();
    await waitFor(() => expect(box.queryAllByRole("button")).toEqual([]));
    const asked = requestsOf(fetch).length;
    await new Promise((done) => setTimeout(done, 300));
    expect(requestsOf(fetch)).toHaveLength(asked); // read again once, not in a circle
  }, 20_000);

  it("a read that failed is asked again when the person comes back to the tab", async () => {
    const { router } = open(serve([LINKED, apiError(500, "server_error"), LINKED]));
    await card();
    const go = (tab: string) => act(() => router.navigate(`/clients/c1?tab=${tab}`));
    await go("overview");
    await go("platform");
    expect(await (await card()).findByRole("button", { name: "Try again" })).toBeVisible();
    await go("overview");
    await go("platform");
    expect(await screen.findByText("Linked")).toBeVisible();
  });

  it.each([
    ["en", "Play, AirPlay, Picture in picture", "Put right: Address that gets the messages, Messages to the platform, Kinds of messages."],
    ["ar", "تشغيل، AirPlay، صورة داخل صورة", "اتظبط: عنوان استقبال الرسايل، الرسايل للمنصة، أنواع الرسايل."],
  ] as const)("(%s) names the buttons of the bar in the page's own letters, and each webhook setting by a name that stands alone", async (language, buttons, right) => {
    const hooks = ["webhook_url", "webhook_enabled", "webhook_events"].map((name) => setting({ name, group: "webhook", applied: true }));
    const bar = setting({ name: "player_settings", group: "player", wanted: { controls: ["play"] }, found: { controls: ["play", "airplay", "pip"] }, state: "differs", applied: true });
    open(serve([{ ...LINKED, job: job({ action: "connect", settings: [bar, ...hooks], settings_before: hooks.map((row) => ({ ...row, state: "differs" as const })) }) }]), MANAGE, language);
    const box = await card(ENDS[language].title);
    expect(plain(box, new RegExp(right.replace(".", "\\.") + "$"))).toBeVisible();
    const list = box.getByText((_text, element) => element?.tagName === "SPAN" && element.children.length === 0 && (element.textContent ?? "").endsWith(buttons));
    expect(list.closest("bdi, code")).toBeNull(); // those are in the fixed-width font
  });

  it("a code this page does not know is still a failure", async () => {
    open(serve([{ ...NONE, job: job({ state: "failed", failure_code: "something_new" }) }]));
    expect((await card()).getByText(/^It did not work\./)).toBeVisible();
    expect(screen.getByText("something_new")).toBeVisible();
  });

  it("a refusal at once is said in words, and the page reads again", async () => {
    const user = userEvent.setup();
    const served = serve([LINKED, { ...LINKED, job: job({ action: "check", state: "running", finished_at: null }) }], { write: () => apiError(409, "job_active") });
    open(served);
    const box = await card();
    await user.click(box.getByRole("button", { name: "Check settings" }));
    expect(await box.findByText("A request about this library is already under way.")).toBeVisible();
    expect(await box.findByText("Running")).toBeVisible();
  });

  it("shows each setting that is different, what was put right, and which ones only VStream can change", async () => {
    const rows = [
      setting({ name: "allowed_domains", group: "protection", wanted: ["a.example.test"], found: ["b.example.test"], state: "differs", applied: true }),
      setting({ found: false, state: "differs" }),
      setting({ name: "player_settings", group: "player", wanted: { preset: "learning", features: { pip: false, notes: true } }, found: { preset: "learning", features: { pip: true, notes: true } }, state: "differs", applied: true }),
      setting({ name: "webhook_url", group: "webhook", wanted: "https://api.a.example.test/x/", found: null, state: "not_reported" }),
      setting({ name: "require_signed_urls", group: "protection", applied: true }),
      setting({ name: "player_settings_source", group: "player", wanted: "custom", found: "custom", applied: true }),
    ];
    open(serve([{ ...LINKED, job: job({ action: "apply", state: "failed", failure_code: "not_applied", settings: rows, settings_before: [{ ...rows[4]!, state: "not_reported", found: null }, { ...rows[5]!, state: "differs", found: "servers" }] }) }]));
    const box = await card();
    expect(box.getByText("Settings that need a look: 4 of 6")).toBeVisible();
    expect(box.getByText("b.example.test")).toBeVisible();
    const pip = box.getByText("Picture in picture").closest("li")!;
    expect(pip).toHaveTextContent("Should be: Off");
    expect(pip).toHaveTextContent("In VStream: On");
    expect(box.queryByText("Notes")).toBeNull(); // the same on both sides
    expect(box.getByText("Not reported")).toBeVisible();
    expect(box.getByText("Put right: Signed links only, Source of the player settings.")).toBeVisible();
    expect(box.getAllByText("The panel only shows this one. Change it in VStream.")).toHaveLength(1);
  });
});

describe.each(["en", "ar"] as const)("The client's video library: the four steps by themselves (%s)", (language) => {
  const say = (text: string) => (language === "ar" ? BOARD_AR[text]! : text.replace(/ · (control|state)$/, ""));
  const setup = (steps: LibraryStep[], extra: Partial<LibraryJob> = {}) => job({ action: "setup", state: "running", finished_at: null, steps, ...extra });
  const show = (library: VideoLibrary, keys = MANAGE, client = {}) => { const served = serve([library], { client }); open(served, keys, language); return served; };
  const box = () => card(say("Video library (VStream)"));
  const text = (element: Element | null) => (element?.textContent ?? "").replace(/[\u2066-\u2069]/g, "");
  const items = async () => { const list = (await box()).getByRole("list", { name: say("Steps of the setup") }); return [...list.children].map(text); };
  const START = ["Set up the library", "Finish the setup", "Try again"];
  const start = async () => { const at = await box(); return START.filter((name) => at.queryByRole("button", { name: say(name) })); };

  it.each([
    ["never started", NONE, "Set up the library", [], {}],
    ["waiting in line", { ...NONE, job: setup(STEPS("queued", "waiting", "waiting", "waiting"), { state: "queued" }) }, null, ["Waiting · state"], {}],
    ["running", { ...LINKED, job: setup(STEPS("done", "running", "waiting", "waiting")) }, null, ["Linked · state", "Running · state"], {}],
    ["done", { ...CONNECTED, job: setup(STEPS("done", "done", "done", "done"), { state: "done", finished_at: AT }) }, null, ["Linked · state", "Done · state", "Done · state", "Test message asked for"], {}],
    ["failed", { ...LINKED, job: setup(STEPS("done", "failed", "waiting", "waiting", { settings: { failure_code: "network" } }), { state: "failed", failure_code: "network" }) }, "Try again", ["Linked · state", "Failed"], { 1: "The panel could not reach VStream." }],
    ["a lost answer", { ...LINKED, job: setup(STEPS("done", "done", "unknown", "waiting"), { state: "unknown" }) }, "Try again", ["Linked · state", "Done · state", "Not sure"], { 2: "The answer was lost, so this may have been done. The panel looks first, before it repeats anything." }],
    ["before the first deploy", { ...LINKED, job: setup(STEPS("done", "done", "waiting", "waiting", { server: { failure_code: "not_deployed" }, test: { failure_code: "not_deployed" } }), { state: "done" }) }, "Finish the setup",
      ["Linked · state", "Done · state", "Waiting for the first deploy", "Waiting for the first deploy"], { 2: "The client's platform has to be deployed on the server first. After that, the setup still has to be finished: it does not go on by itself." }],
  ] as [string, VideoLibrary, string | null, string[], Record<number, string>][])("%s: each step's state and reason, and the one button", async (_case, library, button, badges, reasons) => {
    show(library);
    const steps = await items();
    expect(steps).toHaveLength(4);
    badges.forEach((badge, index) => expect(steps[index]).toContain(say(badge)));
    for (let index = badges.length; index < 4; index++) expect(steps[index]).not.toMatch(new RegExp(["Waiting · state", "Running · state", "Done · state", "Failed"].map(say).join("|")));
    for (const [index, reason] of Object.entries(reasons)) expect(steps[Number(index)]).toContain(say(reason));
    expect(await start()).toEqual(button ? [button] : []);
    if (_case === "done") expect(steps[2]).toMatch(/30 (Dec|ديسمبر)/);
  });

  it.each([
    ["not_deployed", "Waiting for the first deploy"], ["no_server", "Waiting for the client's server"], ["no_domain", "Waiting for the client's domain"],
    ["server_scripts_too_old", "Waiting for the server's update"], ["something_new", "Waiting · state"],
  ])("a wait for %s is said without looking like a fault, and can be gone on from: the API never does it by itself", async (failure_code, badge) => {
    show({ ...LINKED, job: setup(STEPS("done", "done", "waiting", "waiting", { server: { failure_code }, test: { failure_code } }), { state: "done" }) });
    const at = await box();
    expect(at.getAllByText(say(badge))).toHaveLength(2);
    expect(at.queryByRole("alert")).toBeNull();
    const section = at.getByRole("heading", { level: 2 }).closest("section")!;
    expect(section.querySelector("[class*=text-bad], [class*=bg-bad], [class*=warn]")).toBeNull();
    expect(text(section)).not.toContain(say("Failed"));
    expect(await start()).toEqual(["Finish the setup"]);
  });

  it.each([["failed", "Try again"], ["unknown", "Try again"], ["waiting", "Finish the setup"]] as const)("after %s, the button asks for the same setup again, with a code", async (state, name) => {
    const user = userEvent.setup();
    const served = show({ ...LINKED, library_version: 6, job: setup(STEPS("done", "done", state, "waiting", { server: { failure_code: state === "waiting" ? "server_scripts_too_old" : "network" } }), { state: state === "waiting" ? "done" : state }) });
    await user.click((await box()).getByRole("button", { name: say(name) }));
    await user.type(within(await screen.findByRole("dialog")).getByRole("textbox"), "135790");
    await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: language === "ar" ? "تأكيد" : "Confirm" }));
    await waitFor(() => expect(served.sent).toEqual([{ method: "POST", path: "setup/", body: { version: 6 } }]));
  });

  it.each([
    ["both wait", ["waiting", "not_deployed"], ["waiting", "no_server"], ["Finish the setup"]],
    ["one waits for something else", ["waiting", "not_deployed"], ["waiting", "no_domain"], ["Finish the setup"]],
    ["one failed", ["waiting", "not_deployed"], ["failed", "network"], ["Try again"]],
    ["one is unknown", ["unknown", ""], ["waiting", "not_deployed"], ["Try again"]],
    ["one has no reason", ["waiting", "not_deployed"], ["waiting", ""], ["Finish the setup"]],
  ] as [string, [LibraryStepState, string], [LibraryStepState, string], string[]][])("the button goes on with what is left: %s", async (_case, server, test, buttons) => {
    show({ ...LINKED, job: setup(STEPS("done", "done", server[0], test[0], { server: { failure_code: server[1] }, test: { failure_code: test[1] } }), { state: "done" }) });
    await items();
    expect(await start()).toEqual(buttons);
  });

  it("a failure without words here shows its code beside the sentence; a known one does not", async () => {
    show({ ...LINKED, job: setup(STEPS("done", "done", "failed", "waiting", { server: { failure_code: "install_exit_7" } }), { state: "failed", failure_code: "install_exit_7" }) });
    const code = (await box()).getByText("install_exit_7");
    expect(code).toHaveClass("font-mono");
    expect(code).toHaveAttribute("dir", "ltr");
    expect(text(code.parentElement)).toBe(`${say("It did not work.")}install_exit_7`);
    cleanup();
    show({ ...LINKED, job: setup(STEPS("done", "failed", "waiting", "waiting", { settings: { failure_code: "network" } }), { state: "failed", failure_code: "network" }) });
    await items();
    expect(screen.queryByText("network")).toBeNull();
    cleanup();
    show({ ...LINKED, job: setup(STEPS("waiting", "waiting", "waiting", "waiting"), { state: "failed", failure_code: "queue_gone" }) });
    expect((await box()).getByText("queue_gone")).toBeVisible();
  });

  /** The server step's codes (wt/VIDEO_KEYS_CONTRACT.md v1.1, and the panel's own): the button after each, and whether the site is said to be as it was. */
  const SERVER_CODES: [code: string, button: string | null, site: RegExp | null][] = [
    ["library_differs", "fix", /changed nothing on the client's site/], ["other_domain", "fix", /changed nothing on the client's site/], ["new_secrets_needed", "fix", /changed nothing on the client's site/], ["wrong_client", "fix", /changed nothing on the client's site/],
    ["deploy_running", "again", /changed nothing on the client's site/], ["config", "fix", /changed nothing on the client's site/], ["unfinished_deploy", "fix", /changed nothing on the client's site/], ["not_healthy_before", "fix", /already had a problem/],
    ["write_failed", "again", /changed nothing on the client's site/], ["rolled_back", "again", /last working ones back, and the site runs with them/], ["rollback_failed", "fix", /could not put the old ones back/], ["lost", "again", /not known what the server has now/],
    ["server_scripts_too_old", "finish", /changed nothing on the client's site/], ["not_deployed", "finish", null], ["no_server", "finish", null], ["no_domain", "finish", null],
  ];
  const BUTTON: Record<string, string> = { fix: "It is put right, go on", again: "Try again", finish: "Finish the setup" };
  it.each(SERVER_CODES)("the server's %s has words of its own, says what became of the site, and offers what can help", async (failure_code, button, site) => {
    const words = FAILURE_TEXT[failure_code] ?? WAITING_TEXT[failure_code]![1];
    if (site) expect(words).toMatch(site);
    if (failure_code !== "lost") expect(/try again/i.test(words)).toBe(button === "again"); // after that one a key may be asked for in place of the button
    show({ ...LINKED, job: setup(STEPS("done", "done", "failed", "waiting", { server: { failure_code }, test: { failure_code: failure_code in WAITING_TEXT ? failure_code : "" } }), { state: "failed", failure_code }) });
    const steps = await items();
    expect(steps[2]).toContain(say(words));
    expect(steps[2]).not.toContain(say("It did not work."));
    if (failure_code in WAITING_TEXT) expect(steps[2]).not.toContain(say("Failed")); // a wait, whatever its state
    const at = await box();
    expect(at.queryByText(say("It did not work."))).toBeNull();
    expect(Object.values(BUTTON).filter((name) => at.queryByRole("button", { name: say(name) }))).toEqual(button ? [BUTTON[button]] : []);
    // the strongest tone is for one code alone
    expect(at.queryAllByRole("alert").map(text)).toEqual(failure_code === "rollback_failed" ? [say(SITE_MAY_BE_DOWN) + say(words)] : []);
  });

  it("every code of the server's step has its own sentence, in this language", () => {
    const sentences = SERVER_CODES.map(([code]) => say(FAILURE_TEXT[code] ?? WAITING_TEXT[code]![1]));
    expect(sentences.every(Boolean)).toBe(true);
    expect(new Set(sentences).size).toBe(16);
    if (language === "ar") for (const sentence of sentences) expect(sentence).toMatch(/^[\u0600-\u06ff]/);
  });

  it("one of several servers that may be down is said as strongly, beside its name", async () => {
    show({ ...LINKED, job: setup(STEPS("done", "done", "failed", "waiting", { server: { failure_code: "network", servers: [
      { server: "s1", label: "web-1", state: "done", failure_code: "", at: AT }, { server: "s2", label: "web-2", state: "failed", failure_code: "rollback_failed", at: AT },
    ] } }), { state: "failed", failure_code: "network" }) });
    expect(text((await box()).getByRole("alert").closest("li"))).toContain("web-2");
    expect((await box()).getByRole("button", { name: say("It is put right, go on") })).toBeVisible();
  });

  it("a job that ended before any step says why, and can be started again", async () => {
    show({ ...NONE, job: setup(STEPS("waiting", "waiting", "waiting", "waiting"), { state: "failed", failure_code: "not_started" }) });
    expect((await box()).getByText(say("It waited for an hour and never started."))).toBeVisible();
    expect(await start()).toEqual(["Try again"]);
  });

  it("each of the client's servers has its own state", async () => {
    show({ ...LINKED, job: setup(STEPS("done", "done", "failed", "waiting", { server: { failure_code: "network", servers: [
      { server: "s1", label: "web-1", state: "done", failure_code: "", at: AT }, { server: "s2", label: "web-2", state: "failed", failure_code: "something_new", at: AT }, { server: "s3", label: "web-3", state: "waiting", failure_code: "", at: null }, { server: "s4", label: "web-4", state: "failed", failure_code: "network", at: AT },
    ] } }), { state: "failed", failure_code: "network" }) });
    const rows = within((await box()).getByRole("list", { name: say("Servers") })).getAllByRole("listitem").map(text);
    expect(rows).toHaveLength(4);
    expect(rows[3]).toBe(`web-4${say("Failed")}`); // the step above says why
    expect(rows[0]).toMatch(new RegExp(`^web-1${say("Done · state")}30 `));
    expect(rows[1]).toBe(`web-2${say("Failed")}${say("It did not work.")}something_new`);
    expect(rows[2]).toBe("web-3");
  });

  it.each([["something_else", "Something is not ready yet, so the panel cannot go on."]])("needs %s: said in words, with no field", async (needs, words) => {
    show({ ...LINKED, job: setup(STEPS("done", "done", "waiting", "waiting"), { state: "done", needs }) });
    const at = await box();
    expect(at.getByText(say(words))).toBeVisible();
    expect(at.queryAllByRole("textbox")).toEqual([]);
  });

  it.each([["a viewer", VIEW, {}, "An Owner adds the library's key here."], ["an archived client", MANAGE, { status: "archived" }, "The setup waits for the library's own key."], ["a client without a domain", MANAGE, { domain: "" }, "The setup waits for the library's own key."]])("needs the library's key: %s reads that it is missing, and has no field", async (_who, keys, client, words) => {
    show({ ...LINKED, job: setup(STEPS("done", "done", "waiting", "waiting"), { state: "done", needs: "library_key" }) }, keys, client);
    const at = await box();
    expect(at.getByText(say(words))).toBeVisible();
    expect(at.getByRole("heading", { level: 2 }).closest("section")!.querySelector("input")).toBeNull();
  });

  it("a new key is asked for from the menu, after a question and a code", async () => {
    const user = userEvent.setup();
    const served = show(CONNECTED);
    await user.click((await box()).getByRole("button", { name: say("More actions") }));
    await user.click(await screen.findByRole("menuitem", { name: say("Make a new key") }));
    const ask = within(await screen.findByRole("alertdialog", { name: say("Make a new key for this library?") }));
    expect(served.sent).toEqual([]);
    await user.click(ask.getByRole("button", { name: say("Make a new key") }));
    await user.type(within(await screen.findByRole("dialog")).getByRole("textbox"), "135790");
    await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: language === "ar" ? "تأكيد" : "Confirm" }));
    await waitFor(() => expect(served.sent).toEqual([{ method: "POST", path: "rotate/", body: { version: 1 } }]));
  });

  it.each([["no key yet", LINKED, MANAGE], ["a viewer", CONNECTED, VIEW]] as const)("no menu for %s", async (_case, library, keys) => {
    show(library, [...keys]);
    expect((await box()).queryByRole("button", { name: say("More actions") })).toBeNull();
  });

  it("the old key is a reminder until a person says it is deleted", async () => {
    const user = userEvent.setup();
    const served = show({ ...CONNECTED, old_key: { last4: "a1B2", since: AT } });
    const note = within((await box()).getByRole("note"));
    expect(text(note.getByText(say("Delete the library's old key in VStream")).parentElement)).toContain("a1B2");
    await user.click(note.getByRole("button", { name: say("I deleted the old key") }));
    await user.type(within(await screen.findByRole("dialog")).getByRole("textbox"), "135790");
    await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: language === "ar" ? "تأكيد" : "Confirm" }));
    await waitFor(() => expect(served.sent).toEqual([{ method: "POST", path: "old-key-deleted/", body: { version: 1 } }]));
  });

  it("a viewer reads the reminder and who can act on it, without a button", async () => {
    show({ ...CONNECTED, old_key: { last4: null, since: AT } }, VIEW);
    const at = await box();
    expect(within(at.getByRole("note")).queryByRole("button")).toBeNull();
    expect(at.getByText(say("The next step is for someone who may manage clients' video."))).toBeVisible();
  });

  it("holds no secret, no command and no field, in any state: of the key, its last four only", async () => {
    // the older answer's line is not shown either, even when it is sent
    const old = { server: { command: "sudo bash /usr/local/lib/edtech/video-install.sh --library x" } };
    for (const library of [NONE, { ...LINKED, ...old }, { ...CONNECTED, old_key: { last4: "a1B2", since: AT }, job: setup(STEPS("done", "done", "done", "done"), { state: "done" }) }, { ...LINKED, job: setup(STEPS("done", "done", "failed", "waiting"), { state: "failed" }) }] as VideoLibrary[]) {
      show(library);
      const at = await box();
      const section = at.getByRole("heading", { level: 2 }).closest("section")!;
      expect(section.querySelectorAll("input, textarea, code, pre")).toHaveLength(0);
      expect(text(section)).not.toMatch(/sudo|bash|ssh|terminal|webhook secret|API key|\bpaste\b|\bcopy\b|انسخ|الصق|شغّل السطر|هات السر/i);
      cleanup();
    }
    show(CONNECTED);
    const words = text((await box()).getByRole("list", { name: say("Steps of the setup") }));
    expect(words).toContain("x7Qp");
  });

  it("an older API, without steps or a connection, still shows the card: it makes the library, and says what it cannot do", async () => {
    show({ library_version: 0, library_id: null, connected_at: null, job: null });
    expect((await box()).getAllByRole("button").map(text)).toEqual([say("Create library")]);
    cleanup();
    show({ library_version: 1, library_id: LIBRARY, connected_at: null, job: job() });
    expect((await box()).getByText(say("The panel cannot do the rest by itself yet."))).toBeVisible();
    expect(await start()).toEqual([]);
    cleanup();
    show({ library_version: 1, library_id: LIBRARY, connected_at: AT, job: job({ action: "connect" }) });
    expect((await box()).getByText(say("Test message asked for"))).toBeVisible();
  });
});

describe("The client's video library: by hand, while the API cannot set it up by itself", () => {
  const COMMAND = `sudo bash /usr/local/lib/edtech/video-install.sh --library ${LIBRARY} --site a.example.test --staff dashboard.a.example.test`;
  const OLD_NONE: VideoLibrary = { library_version: 0, library_id: null, connected_at: null, server: null, job: null };
  const OLD_LINKED: VideoLibrary = { ...OLD_NONE, library_version: 1, library_id: LIBRARY, server: { command: COMMAND } };
  const names = (box: Awaited<ReturnType<typeof card>>) => box.getAllByRole("listitem").flatMap((item: HTMLElement) => within(item).queryAllByRole("heading").map((head) => head.textContent));

  it.each(["en", "ar"] as const)("(%s) keeps every step a person needs: the line to run, and Connect after it", async (language) => {
    const say = (en: string) => (language === "ar" ? BOARD_AR[en]! : en.replace(/ · \w+$/, ""));
    const user = userEvent.setup();
    const served = serve([OLD_LINKED]);
    open(served, MANAGE, language);
    const box = await card(language === "ar" ? "مكتبة الفيديو (VStream)" : undefined);
    expect(names(box)).toEqual(["Create the library", "Get the two secrets from VStream", "Run this on the client's server", "Connect the library", "Switch on the feature"].map(say));
    const line = box.getByText(COMMAND);
    expect(line.textContent).toBe(COMMAND);
    expect(line).toHaveClass("select-all", "whitespace-pre");
    expect(line.parentElement).toHaveAttribute("dir", "ltr");
    expect([...line.closest("section")!.querySelectorAll("code")].map((item) => item.textContent)).toEqual(["ssh -t", "v1.4.2", "edtech-ops-setup.sh", COMMAND]);
    expect(box.queryAllByRole("textbox")).toEqual([]);
    await user.click(box.getByRole("button", { name: say("Connect · state") }));
    await user.type(within(await screen.findByRole("dialog")).getByRole("textbox"), "135790");
    await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: language === "ar" ? "تأكيد" : "Confirm" }));
    await waitFor(() => expect(served.sent).toEqual([{ method: "POST", path: "connect/", body: { version: 1 } }]));
  });

  it("makes the library first, and says after a connect whose test message was not sent what to press", async () => {
    open(serve([OLD_NONE]));
    let box = await card();
    expect(box.getAllByRole("button").map((item) => item.textContent)).toEqual(["Create library"]);
    expect(box.getByText("The line appears here once the library is linked.")).toBeVisible();
    cleanup();
    open(serve([{ ...OLD_LINKED, job: job({ action: "connect", state: "failed", failure_code: "test_not_sent" }) }]));
    box = await card();
    expect(box.getByText("The settings are in place, but the test message was not sent. Press Connect.")).toBeVisible();
    cleanup();
    open(serve([{ ...OLD_LINKED, connected_at: AT, job: job({ action: "connect" }) }]));
    box = await card();
    expect(box.getByRole("button", { name: "Connect again" })).toBeVisible();
    expect(box.getByText(/does not say that the message arrived/)).toBeVisible();
  });

  it("goes as soon as the API has steps or a connection of its own", async () => {
    for (const own of [{ connection: null }, { job: job({ action: "setup", steps: STEPS("done", "waiting", "waiting", "waiting") }) }]) {
      open(serve([{ ...OLD_LINKED, ...own }]));
      const box = await card();
      expect(names(box)).toEqual(["Create the library", "Write its settings", "Connect the server", "Test message"]);
      expect(box.queryByText(COMMAND)).toBeNull();
      cleanup();
    }
  });
});

describe("Where the videos are, in Data and video", () => {
  const storage = async () => within((await screen.findByRole("heading", { name: "Data and video" })).closest("section")!);
  it.each([
    ["no library", [NONE], "On the server"],
    ["the switch is off", [apiError(404, "not_found")], "On the server"],
    ["a library not connected", [LINKED], "VStream library linked, its setup is not finished"],
    ["a connected library", [CONNECTED], "VStream library set up"],
    ["a library connected through an older API", [{ library_version: 1, library_id: LIBRARY, connected_at: AT, job: null }], "VStream library set up"],
  ] as [string, (VideoLibrary | Response)[], string][])("with %s says so, from the library's own answer, asked for once", async (_case, answers, text) => {
    const { fetch } = open(serve(answers));
    const box = await storage();
    expect(await box.findByText(text)).toBeVisible();
    expect(box.queryByRole("radio")).toBeNull();
    expect(box.queryByText("VStream")).toBeNull(); // no locked choice
    expect(requestsOf(fetch).filter((line) => line.includes("/library/job/"))).toHaveLength(1);
  });

  it("claims nothing after a failed read", async () => {
    open(serve([apiError(500, "server_error")]));
    expect(await (await storage()).findByRole("button", { name: "Try again" })).toBeVisible();
    expect((await storage()).queryByText("On the server")).toBeNull();
  });

  it("claims nothing without video.view", async () => {
    open(serve([LINKED]), ["clients.view", "servers.view"]);
    expect((await storage()).getByText("Not available for your role")).toBeVisible();
    expect((await storage()).queryByText("On the server")).toBeNull();
  });
});

describe("The client's video library: words and rules", () => {
  it("has a name for every player option that the backend sends", () => {
    const backend = import.meta.glob<string>("../../../../backend/video/library_jobs.py", { query: "?raw", import: "default", eager: true });
    const source = Object.values(backend)[0]!;
    const names = (block: string) => [...(new RegExp(`^${block} = \\(([^)]*)\\)`, "m").exec(source)?.[1] ?? "").matchAll(/"(\w+)"/g)].map((match) => match[1]!);
    const watermark = [...(/^WATERMARK = \{([^}]*)\}/m.exec(source)?.[1] ?? "").matchAll(/^ {4}"(\w+)":/gm)].map((match) => match[1]!);
    expect(watermark.length).toBeGreaterThan(5);
    const options = [...watermark, ...names("PLAYER_ON"), ...names("PLAYER_OFF"), "primary_color", "controls", "preset", "logo_enabled", "logo_position"];
    expect(options.length).toBeGreaterThan(30);
    expect(options.filter((name) => !(name in OPTION_TEXT))).toEqual([]);
    expect(names("CONTROLS").length).toBeGreaterThan(5);
    expect(names("CONTROLS").filter((name) => !(name in CONTROL_TEXT))).toEqual([]);
  });

  it("has words for every way that the backend says a test message, or a library left behind, went wrong", () => {
    const source = Object.values(import.meta.glob<string>("../../../../backend/video/library_jobs.py", { query: "?raw", import: "default", eager: true }))[0]!;
    const codes = ["TEST_FAILURES", "LEFT_BEHIND"].flatMap((block) => [...(new RegExp(`^${block} = \\(([^)]*)\\)`, "m").exec(source)?.[1] ?? "").matchAll(/"(\w+)"/g)].map((match) => match[1]!));
    expect(codes).toEqual(expect.arrayContaining(["test_not_sent", "test_refused", "test_unsure", "created_not_linked"]));
    expect(codes.filter((code) => !(code in FAILURE_TEXT))).toEqual([]);
    expect(source).toContain('"library_of_another"');
    expect(FAILURE_TEXT).toHaveProperty("library_of_another");
  });

  it("has the Arabic of every sentence, and shows no English one", async () => {
    const source = readSources([".tsx"]).find(([path]) => path.endsWith("features/video/VideoLibraryCard.tsx"))![1];
    const inFile = [...source.matchAll(/(?:fill\(|button\("\w+", |same: |differs: |not_reported: |\? |: )"((?:[^"\\]|\\.)*)"/g)].map((match) => match[1]!).filter((text) => /^[A-Z].* /.test(text) && !/^[a-z-]+$/.test(text));
    expect(inFile.length).toBeGreaterThan(25);
    expect([...ALL_TEXTS, ...inFile].filter((text) => !Object.hasOwn(BOARD_AR, text))).toEqual([]);
    open(serve([NONE]), MANAGE, "ar");
    const box = await card("مكتبة الفيديو (VStream)");
    expect(box.getByRole("button", { name: "جهّز المكتبة" })).toBeVisible();
  });

  it.each([["en", "Click to select the whole library number"], ["ar", "دوس علشان تحدده كله"]] as const)("the library's number has its hint in the page's language (%s)", async (language, hint) => {
    open(serve([{ ...NONE, job: job({ state: "failed", failure_code: "library_exists" }) }]), MANAGE, language);
    expect(await screen.findByText(LIBRARY)).toHaveAttribute("title", hint);
  });

  it("asks for the code in Arabic", async () => {
    const user = userEvent.setup();
    open(serve([LINKED]), MANAGE, "ar");
    await user.click((await card("مكتبة الفيديو (VStream)")).getByRole("button", { name: "كمّل التجهيز" }));
    expect(await within(await screen.findByRole("dialog")).findByText(/تغيير مكتبة الفيديو أو باقة الفيديو بتاعة عميل\./)).toBeVisible();
  });

  it("compares options as the API does: order and letter case mean nothing, what else VStream holds is not ours", () => {
    expect(differingOptions({ color: "#64748B", controls: ["play", "seek"], features: { pip: false } }, { color: "#64748b", controls: ["seek", "play"], features: { pip: false, more: 1 }, other: 2 })).toEqual([]);
    expect(differingOptions({ features: { pip: false } }, {})).toEqual([{ name: "pip", wanted: false, found: undefined }]);
    expect([domainProblem("a.example.test"), domainProblem(""), domainProblem("api.a.example.test")]).toEqual([null, "no_domain", "domain_not_apex"]);
  });
});
