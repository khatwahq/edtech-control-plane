import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { api } from "@/lib/api/api";
import { apiError, meWith, requestsOf } from "@/test/api";
import { readFrontendFile } from "@/test/files";
import { renderApp } from "@/test/renderApp";

import { FIELD_NAMES } from "./brandFields";
import type { BrandField, OnboardingDetail, RecoveryServer } from "./onboardingApi";
import { ALL_CHECK_WORDS, STEP_WORDS } from "./wizardSteps";
import { BOARD_AR } from "@/i18n/designBoards";

const STEP_KEYS = ["client", "contract", "payment", "server", "server_setup", "server_confirm", "domain", "team_access", "recovery_key", "prepare", "brand", "deploy"];

function detail(over: Partial<OnboardingDetail> = {}): OnboardingDetail {
  const brand = Object.fromEntries(FIELD_NAMES.map((name) => [name, ""])) as Record<BrandField, string>;
  Object.assign(brand, { name_primary: "Example Co", color_primary: "#1f3a8a", color_accent: "#f2b01e", font_body: "Cairo", font_display: "Cairo", lang: "ar" });
  return {
    id: "o1", client: { id: "c1", name: "Example Co", slug: "example-co" }, brand_done: false, steps_done: 2, steps_total: 12, resume_step: "brand",
    updated_at: "2026-12-16T10:00:00Z", created_at: "2026-12-16T09:00:00Z", version: 3,
    steps: STEP_KEYS.map((key, index) => ({
      key, title: key === "brand" ? "Brand" : `Step ${key}`, hint: "A hint", live: key === "brand",
      state: index < 2 ? "done" : key === "brand" ? "current" : "next", checked: true, link: null,
    })),
    brand, problems: {}, labels: {},
    assets: { logo: { present: false, size: 0, suffix: "" }, iconmark: { present: false, size: 0, suffix: "" }, favicon: { present: false, size: 0, suffix: "" } },
    preview: { light_surface: "white", dark_surface: "black", header_text: "white" },
    brand_request: { enabled: false, reason: "Needs the owner's GitHub token to open the platform request." },
    ...over,
  } as OnboardingDetail;
}

const summary = (d: OnboardingDetail) => ({ id: d.id, client: d.client, brand_done: d.brand_done, steps_done: d.steps_done, steps_total: d.steps_total, resume_step: d.resume_step, updated_at: d.updated_at, created_at: d.created_at });

describe("the onboarding wizard (W-1)", () => {
  it("numbers and counts the steps as the API does: an optional one has no number", async () => {
    const d = detail({ resume_step: "payment", steps_done: 4, steps_total: 11 });
    const steps = d.steps.map((step, index) => ({ ...step, optional: index === 1, number: index === 1 ? null : index ? index : 1 }));
    renderApp("/onboarding/o1", meWith("clients.onboard"), wizard({ ...d, steps }));
    const nav = await screen.findByRole("navigation", { name: "Wizard steps" });
    expect(within(nav).getByText("Setting up the client · 4 of 11 done")).toBeVisible();
    expect(screen.getByText("Step 2 of 11")).toBeVisible(); // third in the list, second by the API's number
    expect(nav.querySelectorAll("li")[1]).toHaveTextContent("Optional");
  });

  it("says in Arabic that a step is optional", async () => {
    const d = detail();
    const steps = d.steps.map((step, index) => ({ ...step, optional: index === 1 }));
    renderApp("/onboarding/o1", { ...meWith("clients.onboard"), language: "ar" as const }, (_request, url) => (url.pathname === "/api/onboarding/o1/" ? Response.json({ ...d, steps }) : undefined));
    const step = (await screen.findByText(/^اختيارية/)).closest("li")!;
    expect(step).not.toHaveTextContent("Optional");
  });

  it("lists the onboardings in progress and lets a person resume one", async () => {
    const d = detail();
    renderApp("/onboarding", meWith("clients.onboard"), (_request, url) => {
      if (url.pathname === "/api/onboarding/") return Response.json({ results: [summary(d)] });
      if (url.pathname === "/api/onboarding/clients/") return Response.json({ results: [{ id: "c2", name: "Second Co", slug: "second-co" }] });
      return undefined;
    });
    expect(await screen.findByText("Example Co")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Continue Example Co" })).toHaveAttribute("href", "/onboarding/o1");
    expect(screen.getByRole("form", { name: "Set up a new client" })).toBeInTheDocument();
    expect(screen.getByText("2 of 12 steps")).toBeVisible();
    expect(screen.getByText(/^Now at: Brand · last change/)).toBeVisible();
  });

  it("without clients.onboard the page is refused and nothing is asked", async () => {
    const { fetch } = renderApp("/onboarding", meWith("clients.view"));
    expect(await screen.findByText("You don't have access to this page")).toBeInTheDocument();
    expect(requestsOf(fetch).filter((line) => line.includes("/api/onboarding"))).toEqual([]);
  });

  const checks = (over: Record<string, [string, string]> = {}) => ({ results: STEP_KEYS.map((step) => ({ step, code: over[step]?.[0] ?? "not_checked", status: over[step]?.[1] ?? "off" })) });
  const wizard = (d: OnboardingDetail, found = checks(), more: (request: Request, url: URL) => Response | undefined | Promise<Response | undefined> = () => undefined) => (request: Request, url: URL) => {
    if (url.pathname === "/api/onboarding/o1/checks/") return Response.json(found);
    if (url.pathname === "/api/onboarding/o1/" && request.method === "GET") return Response.json(d);
    return more(request, url);
  };

  it("opens the step the person left, beside the 12 steps with the done ones marked", async () => {
    renderApp("/onboarding/o1", meWith("clients.onboard"), wizard(detail()));
    const steps = within(await screen.findByRole("navigation", { name: "Wizard steps" }));
    expect(steps.getAllByRole("listitem")).toHaveLength(12);
    expect(steps.getByText("Setting up the client · 2 of 12 done")).toBeVisible();
    expect(steps.getByRole("button", { name: /^Contract, done/ })).toBeVisible();
    expect(steps.getByRole("button", { current: "step" })).toHaveTextContent("Brand");
    expect(screen.getByText("Step 11 of 12")).toBeVisible();
    expect(screen.getByRole("form", { name: "Brand" })).toBeInTheDocument();
  });

  it("moves with Continue and Back, keeps the place on the server and says what the check found", async () => {
    const user = userEvent.setup();
    const kept: unknown[] = [];
    renderApp("/onboarding/o1", meWith("clients.onboard"), wizard(detail({ resume_step: "contract" }), checks({ contract: ["contract_ended", "warn"], payment: ["brand_new_code", "blocked"] }), async (request, url) => {
      if (url.pathname !== "/api/onboarding/o1/step/") return undefined;
      kept.push(await request.json());
      return Response.json(detail({ resume_step: "payment", version: 4 }));
    }));
    expect(await screen.findByText("The recorded contract has ended.")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Continue" }));
    expect(screen.getByRole("heading", { name: "First payment", level: 2 })).toHaveFocus();
    expect(screen.getByText("Something this step needs is still missing.")).toBeVisible(); // a code the panel does not know yet
    await waitFor(() => expect(kept).toEqual([{ step: "payment", version: 3 }]));
    await user.click(screen.getByRole("button", { name: "Back" }));
    expect(screen.getByRole("heading", { name: "Contract", level: 2 })).toBeVisible();
  });

  it("saves what was typed in Brand before leaving, by any way out, and stays when it cannot", async () => {
    const user = userEvent.setup();
    const sent: string[] = [];
    let refuse = true;
    const { router } = renderApp("/onboarding/o1", meWith("clients.onboard"), wizard(detail(), checks(), async (request, url) => {
      if (request.method !== "PUT") return undefined;
      const body = await request.json() as { version: number; step?: string; values?: { name_primary: string } };
      sent.push(`${url.pathname.split("/").at(-2)} v${body.version} ${body.step ?? body.values!.name_primary}`);
      if (body.values && refuse) return apiError(503, "unavailable");
      return Response.json(detail({ version: body.version + 1, ...(body.values ? { brand: { ...detail().brand, ...body.values } } : {}) }));
    }));
    const name = await screen.findByRole("textbox", { name: "Brand name" });
    await user.clear(name);
    await user.type(name, "New Co");
    await user.click(screen.getByRole("button", { name: "Continue" }));
    await waitFor(() => expect(sent).toEqual(["brand v3 New Co"]));
    expect(screen.getByRole("form", { name: "Brand" })).toBeVisible(); // refused: still here, with the text
    expect(name).toHaveValue("New Co");
    refuse = false;
    await user.click(screen.getByRole("button", { name: "Save and leave" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/onboarding"));
    expect(sent.at(-1)).toBe("brand v3 New Co");
  });

  it("saves the typed text when the person leaves by the sidebar, and lets them go without it when it is refused", async () => {
    const user = userEvent.setup();
    let puts = 0;
    const { router } = renderApp("/onboarding/o1", meWith("clients.onboard", "clients.view"), wizard(detail(), checks(), (request, url) => {
      if (request.method !== "PUT" || !url.pathname.endsWith("/brand/")) return undefined;
      puts += 1;
      return apiError(409, "stale_version");
    }));
    await user.type(await screen.findByRole("textbox", { name: "Brand name" }), " Two");
    const closing = new Event("beforeunload", { cancelable: true });
    window.dispatchEvent(closing);
    expect(closing.defaultPrevented).toBe(true); // closing the tab asks first
    await user.click(screen.getByRole("link", { name: "Clients" }));
    expect(await screen.findByText(/Someone else changed this/)).toBeVisible();
    expect(router.state.location.pathname).toBe("/onboarding/o1");
    expect(puts).toBe(1);
    await user.click(screen.getByRole("button", { name: "Leave without saving" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/clients"));
  });

  it("says that the client is live once the first deploy is done", async () => {
    const d = detail({ resume_step: "deploy" });
    renderApp("/onboarding/o1", meWith("clients.onboard", "clients.view"), wizard({ ...d, steps: d.steps.map((step) => (step.key === "deploy" ? { ...step, state: "done" as const } : step)) }));
    expect(await screen.findByText("The client's platform is live.")).toBeVisible();
    expect(screen.getByText("Some steps are still open. They stay in the list beside this one.")).toBeVisible();
    expect(screen.getByRole("link", { name: "Open the client's page" })).toHaveAttribute("href", "/clients/c1");
  });

  it("of several quick moves the last one is kept, on the version the first answer gave", async () => {
    const user = userEvent.setup();
    const sent: unknown[] = [];
    let release: () => void = () => undefined;
    const first = new Promise<void>((resolve) => { release = resolve; });
    renderApp("/onboarding/o1", meWith("clients.onboard"), wizard(detail({ resume_step: "client" }), checks(), async (request, url) => {
      if (!url.pathname.endsWith("/step/")) return undefined;
      const body = await request.json() as { version: number };
      sent.push(body);
      if (sent.length === 1) await first;
      return Response.json(detail({ version: body.version + 1 }));
    }));
    const next = await screen.findByRole("button", { name: "Continue" });
    for (let n = 0; n < 3; n++) await user.click(next);
    release();
    await waitFor(() => expect(sent).toEqual([{ step: "contract", version: 3 }, { step: "server", version: 4 }]));
  });

  it("says whether anyone can log in and whether the recovery key is set, and leads a keeper to the list", async () => {
    const user = userEvent.setup();
    renderApp("/onboarding/o1", meWith("clients.onboard", "servers.access.manage"), wizard(detail({ resume_step: "team_access" }), checks({ team_access: ["access_key_missing", "blocked"], recovery_key: ["recovery_key_set", "ok"] })));
    expect(await screen.findByText("No one is on the list yet.")).toBeVisible();
    expect(screen.getByRole("link", { name: "Open Server access" })).toHaveAttribute("href", "/server-access");
    await user.click(screen.getByRole("button", { name: /^Company recovery key/ }));
    expect(screen.getByText("The company recovery key is set. Prepare adds it to the server by itself; there is nothing to do here.")).toBeVisible();
  });

  const KEY = { fingerprint: "SHA256:exampleexampleexampleexampleexampleexample0" };
  /** One row as the backend answers it (backend/tests/onboarding/test_recovery_step.py); the names are compared below. */
  const SERVER = (label: string, sealed_at: string | null, stored_at: string | null = null, more: Partial<RecoveryServer> = {}): RecoveryServer =>
    ({ server: label, label, status: "ready", sealed_at, sealed_with: sealed_at ? "current" : null, stored_at, ...more });
  const SET = { en: "The company recovery key is set. Prepare adds it to the server by itself; there is nothing to do here.", ar: "مفتاح طوارئ الشركة متحدّد. التجهيز بيضيفه للسيرفر لوحده، ومفيش حاجة تعملها هنا." };
  const NOT_SET = { en: /^The company recovery key is not set yet. It is set once for the whole company, not for this client/, ar: /^مفتاح طوارئ الشركة لسه متحدّدش. بيتحدّد مرة واحدة للشركة كلها، مش للعميل ده/ };

  describe.each(["en", "ar"] as const)("the company recovery key step (%s)", (language) => {
    const say = (english: string) => (language === "ar" ? BOARD_AR[english]! : english);
    async function open(over: Partial<OnboardingDetail>, code: [string, string]) {
      renderApp("/onboarding/o1", { ...meWith("clients.onboard"), language }, wizard(detail({ resume_step: "recovery_key", ...over }), checks({ recovery_key: code })));
      const step = within(await screen.findByRole("region", { name: say("Company recovery key") }));
      // what it is, once; and no work for the reader, whatever the state
      expect(await step.findByText(say("It is a lock that only the company's owners can open. They keep its key offline, and the panel itself cannot open it."))).toBeVisible();
      expect(step.queryByText(say("What you do"))).toBeNull();
      expect(step.getAllByRole("button").map((button) => button.textContent)).toEqual([say("Back"), say("Continue")]);
      expect(step.queryByRole("link")).toBeNull();
      return step;
    }
    const SAVED: [string, string] = ["recovery_key_set", "ok"];

    it.each([
      ["planned", null, "It is added with Prepare"],
      ["provisioned", null, "It is added with Prepare"],
      // no reason is given: it may have been prepared before the panel recorded this, or sealed to an earlier company key
      ["ready", "Not recorded yet for this server", null],
      ["maintenance", "Not recorded yet for this server", null],
      [undefined, "Not recorded yet for this server", null],
      ["a_word_from_later", "Not recorded yet for this server", null],
    ])("a server with no day (%s) is no alarm, and asks for nothing", async (status, title, beside) => {
      const steps = detail().steps.map((row) => (row.key === "recovery_key" ? { ...row, state: "done" as const } : row));
      const step = await open({ recovery_key: KEY, recovery_servers: [{ ...SERVER("example-co-prod", null), status }], steps }, SAVED);
      const row = await step.findByRole("listitem");
      expect(row.textContent).toBe(`${title ? say(title) : ""}example-co-prod${beside ? say(beside) : ""}`);
      expect(row).toHaveClass("bg-soft");
      expect(row.querySelector("[class*=warn], [class*=bad]")).toBeNull();
      expect(step.getByText(SET[language])).toBeVisible();
      expect(step.queryByRole("alert")).toBeNull();
      expect(screen.getByRole("button", { current: "step" })).toHaveTextContent(say("done")); // the step stays done
    });

    it("a server that has the key says so whatever its status", async () => {
      const step = await open({ recovery_key: KEY, recovery_servers: [SERVER("example-co-prod", "2026-12-20T10:00:00Z")] }, SAVED);
      expect((await step.findByRole("listitem")).textContent).toContain(say("The company recovery key was added to this server"));
      expect(step.queryByText(say("Not recorded yet for this server"))).toBeNull();
    });

    it("a server locked with the company's old key: grey, no alarm and nothing to press, and the old key must be kept", async () => {
      const steps = detail().steps.map((row) => (row.key === "recovery_key" ? { ...row, state: "done" as const } : row));
      const older = SERVER("example-co-old", null, null, { sealed_with: "older" });
      const step = await open({ recovery_key: KEY, recovery_servers: [SERVER("example-co-prod", "2026-12-20T10:00:00Z"), older, { ...older, server: "s3", label: "example-co-old-2" }], steps }, SAVED);
      const row = (await step.findAllByRole("listitem"))[1]!;
      expect(row.textContent).toBe(`${say("This server is locked with the company's old key")}example-co-old`); // the API gives no day for it
      expect(row).toHaveClass("bg-soft");
      expect(row.querySelector("[class*=warn], [class*=bad]")).toBeNull();
      expect(step.getAllByText(say("The owners must keep the old key as long as a server is locked with it."))).toHaveLength(1);
      expect(step.queryByRole("alert")).toBeNull();
      expect(screen.getByRole("button", { current: "step" })).toHaveTextContent(say("done"));
    });

    it("no word of an old key when no server is locked with one", async () => {
      const step = await open({ recovery_key: KEY, recovery_servers: [SERVER("example-co-prod", "2026-12-20T10:00:00Z"), SERVER("example-co-new", null, null, { status: "planned" })] }, SAVED);
      await step.findAllByRole("listitem");
      expect(step.queryByText(say("The owners must keep the old key as long as a server is locked with it."))).toBeNull();
    });

    it("a panel that does not say with which key gives the day for the current one only", async () => {
      const before: RecoveryServer = { server: "s1", label: "example-co-prod", sealed_at: "2026-12-20T10:00:00Z", stored_at: null };
      const step = await open({ recovery_key: KEY, recovery_servers: [before] }, SAVED);
      expect((await step.findByRole("listitem")).textContent).toContain(say("The company recovery key was added to this server"));
    });

    it("a key that is set but not valid is not \"not set\": it is put right on the panel's own server", async () => {
      // the check knows only that no usable key is there (recovery_key_missing); the setup itself says why
      const step = await open({ recovery_key: null, recovery_key_invalid: true, recovery_servers: [] }, ["recovery_key_missing", "blocked"]);
      expect(await step.findByText(say("The company recovery key is set, but it is not a valid key. It is put right once on the panel's own server, not for this client, by whoever looks after that server."))).toBeVisible();
      expect(step.queryByText(NOT_SET[language])).toBeNull();
      expect(step.queryByText(say("The key's fingerprint"))).toBeNull();
    });

    it("set, with no server named: Prepare adds it by itself, and its fingerprint can be selected", async () => {
      const step = await open({ recovery_key: KEY, recovery_servers: [] }, SAVED);
      expect(await step.findByText(SET[language])).toBeVisible();
      expect(step.getByText(KEY.fingerprint)).toHaveClass("select-all");
      expect(step.queryByRole("list")).toBeNull();
    });

    it("on its servers: one line each, with the day; a locked copy in the panel is told only when there is one", async () => {
      const step = await open({ recovery_key: KEY, recovery_servers: [
        SERVER("example-co-prod", "2026-12-20T10:00:00Z", "2026-12-21T10:00:00Z"), SERVER("example-co-media", "2026-12-22T10:00:00Z"), SERVER("example-co-new", null),
      ] }, SAVED);
      const rows = (await step.findAllByRole("listitem")).map((row) => row.textContent!.replace(/[\u2066-\u2069]/g, ""));
      expect(rows).toEqual(language === "ar"
        ? ["مفتاح الطوارئ بتاع الشركة اتضاف للسيرفر دهexample-co-prod20 ديسمبر 2026نسخته المقفولة محفوظة في اللوحة من 21 ديسمبر 2026", "مفتاح الطوارئ بتاع الشركة اتضاف للسيرفر دهexample-co-media22 ديسمبر 2026", "مش متسجّل عندنا لسه للسيرفر دهexample-co-new"]
        : ["The company recovery key was added to this serverexample-co-prod20 Dec 2026Its locked copy is in the panel since 21 Dec 2026", "The company recovery key was added to this serverexample-co-media22 Dec 2026", "Not recorded yet for this serverexample-co-new"]);
      expect(step.getAllByText(KEY.fingerprint)).toHaveLength(1);
      expect(step.queryByText(SET[language])).toBeNull();
    });

    it("for someone who may not see servers the list is empty: the key is set, and nothing is said of any server", async () => {
      const step = await open({ recovery_key: KEY, recovery_servers: [] }, SAVED);
      expect(await step.findByText(SET[language])).toBeVisible();
      expect(step.getByText(KEY.fingerprint)).toBeVisible();
      expect(step.queryByRole("list")).toBeNull();
      expect(step.queryByText(say("Not recorded yet for this server"))).toBeNull();
    });

    it("not set: who sets it, once for the company, and nothing to press", async () => {
      const step = await open({ recovery_key: null, recovery_key_invalid: false, recovery_servers: [] }, ["recovery_key_missing", "blocked"]);
      expect(await step.findByText(NOT_SET[language])).toBeVisible();
      expect(step.queryByText(say("The key's fingerprint"))).toBeNull();
      expect(step.queryByText(/Mac/)).toBeNull();
    });

    it.each([[SAVED, SET], [["recovery_key_missing", "blocked"] as [string, string], NOT_SET]] as const)("a panel that does not name the key yet still says where it stands (%s)", async (code, text) => {
      const step = await open({}, [...code]);
      expect(await step.findByText(text[language])).toBeVisible();
      expect(step.queryByText(say("The key's fingerprint"))).toBeNull();
      expect(step.queryByRole("list")).toBeNull();
    });
  });

  it("reads the names the backend sends", () => {
    const view = readFrontendFile("../backend/onboarding/readiness.py"), servers = readFrontendFile("../backend/deployments/sealed_servers.py");
    for (const name of ["recovery_key", "recovery_key_invalid", "recovery_servers"]) expect(view).toContain(`"${name}": `);
    // exactly the row the API answers: the sample can neither hold a field that is not sent nor miss one
    const answered = servers.slice(servers.lastIndexOf("return ["));
    expect(Object.keys(SERVER("a", null)).sort()).toEqual([...answered.matchAll(/^ +"(\w+)": /gm)].map((match) => match[1]!).sort());
    // and every field and value that the backend's own test reads is one the sample and the screen know
    const theirs = readFrontendFile("../backend/tests/onboarding/test_recovery_step.py");
    const read = new Set([...theirs.matchAll(/\brow\["(\w+)"\]/g)].map((match) => match[1]!));
    expect([...read].sort()).toEqual(["label", "sealed_at", "sealed_with", "status", "stored_at"]);
    for (const name of read) expect(Object.keys(SERVER("a", null))).toContain(name);
    expect(theirs).toContain('held = {"a": "current", "b": None, "c": "older", "d": None}');
    expect(theirs).toContain('rows["b"] == rows["c"] == rows["d"] == (None, None)'); // an older one has no day
    expect(readFrontendFile("../backend/envbackup/services.py")).toContain('{"fingerprint": ');
  });

  it("an optional video step has no number, moves no other number, and leads to the client's Platform tab", async () => {
    const user = userEvent.setup();
    const base = detail();
    const at = STEP_KEYS.indexOf("domain") + 1;
    const numbered = base.steps.map((step, index) => ({ ...step, number: index + 1, optional: false }));
    const video = { ...numbered[at]!, key: "video", title: "Video library", state: "current" as const, number: null, optional: true };
    const d = detail({ resume_step: "video", steps: [...numbered.slice(0, at), video, ...numbered.slice(at)] });
    const found = { results: [...checks().results, { step: "video", code: "library_missing", status: "warn" }] };
    renderApp("/onboarding/o1", meWith("clients.onboard", "clients.view", "servers.view", "video.view"), wizard(d, found));
    const steps = within(await screen.findByRole("navigation", { name: "Wizard steps" }));
    expect(steps.getByText("Setting up the client · 2 of 12 done")).toBeVisible();
    expect(steps.getByRole("button", { current: "step" })).toHaveTextContent("Video libraryOptional · The client's own video library.");
    expect(screen.getByText("Optional step")).toBeVisible();
    expect(await screen.findByText("The client has no library yet. You can continue without it.")).toBeVisible();
    expect(screen.getByRole("link", { name: "Open the video library" })).toHaveAttribute("href", "/clients/c1?tab=platform");
    await user.click(screen.getByRole("button", { name: "Continue" }));
    expect(screen.getByText("Step 8 of 12")).toBeVisible(); // team access, its place without the video step
  });

  it("opens the step to resume when the video step it was on is gone from a newer answer", async () => {
    const base = detail({ resume_step: "contract" });
    let d = detail({ resume_step: "video", steps: [...base.steps, { ...base.steps[0]!, key: "video", number: null, optional: true }] });
    const { store } = renderApp("/onboarding/o1", meWith("clients.onboard"), (request, url) => wizard(d)(request, url));
    expect(await screen.findByText("Optional step")).toBeVisible();
    d = base;
    store.dispatch(api.util.invalidateTags(["Onboarding"]));
    expect(await screen.findByRole("heading", { name: "Contract", level: 2 })).toBeVisible();
    expect(screen.getByText("Step 2 of 12")).toBeVisible();
  });

  it.each([["the libraries", ["clients.view", "servers.view"]], ["the servers", ["clients.view", "video.view"]]])("the video step offers no link to someone who may not see %s", async (_what, keys) => {
    const base = detail();
    renderApp("/onboarding/o1", meWith("clients.onboard", ...keys), wizard(detail({ resume_step: "video", steps: [...base.steps, { ...base.steps[0]!, key: "video", number: null, optional: true }] }), { results: [{ step: "video", code: "hidden", status: "off" }] }));
    expect(await screen.findByText("Only someone who may see the video libraries sees where this stands.")).toBeVisible();
    expect(screen.queryByRole("link", { name: "Open the video library" })).toBeNull();
  });

  it("offers a step's own action only to who may do it, and says who else can", async () => {
    const user = userEvent.setup();
    const server = { id: "s1", label: "client-1", address: "", status: "planned", archived_at: null, client: "c1" };
    const { fetch } = renderApp("/onboarding/o1", meWith("clients.onboard", "servers.view"), wizard(detail({ resume_step: "prepare" }), checks({ prepare: ["hidden", "off"] }), (_request, url) =>
      (url.pathname === "/api/servers/" ? Response.json({ count: 1, next: null, previous: null, results: [server] }) : undefined)));
    expect(await screen.findByText("client-1")).toBeVisible();
    expect(screen.getByText("No address yet")).toBeVisible();
    expect(screen.getByText("Only an Owner can do this step.")).toBeVisible();
    expect(await screen.findByText("Only an Owner sees where this stands.")).toBeVisible();
    expect(screen.queryByRole("button", { name: "Prepare server" })).toBeNull();
    expect(requestsOf(fetch)).toContain("GET /api/servers/?client=c1");
    await user.click(screen.getByRole("button", { name: /^Team access/ }));
    expect(screen.getByText("Only someone who may change that list opens it. Ask an Owner.")).toBeVisible();
    expect(screen.queryByRole("link", { name: "Open Server access" })).toBeNull();
    await user.click(screen.getByRole("button", { name: /^Contract/ }));
    expect(screen.queryByRole("link", { name: "Open the Money tab" })).toBeNull(); // no finance permission
  });

  it("shows a problem next to its own field and no JSON or path anywhere", async () => {
    const d = detail({ problems: { color_primary: ["The brand name on the student header is too faint to read: 3.2 to 1, it needs 7 to 1. Pick a different colour."], logo: ["Upload a file."] } });
    renderApp("/onboarding/o1", meWith("clients.onboard"), (_request, url) => (url.pathname === "/api/onboarding/o1/" ? Response.json(d) : undefined));
    expect(await screen.findByText(/too faint to read: 3.2 to 1/)).toBeInTheDocument();
    expect(screen.getByText("Upload a file.")).toBeInTheDocument();
    expect(document.body.textContent).not.toMatch(/brand\.json|\$\.|schema|\.json/);
  });

  it("saves the typed values with the version, and shows a stale version as a plain sentence", async () => {
    const d = detail();
    const user = userEvent.setup();
    let stale = true;
    const { fetch } = renderApp("/onboarding/o1", meWith("clients.onboard"), async (request, url) => {
      if (url.pathname === "/api/onboarding/o1/brand/" && request.method === "PUT") {
        const body = (await request.json()) as { version: number; values: Record<string, string> };
        expect(body.version).toBe(3);
        expect(body.values.name_primary).toBe("Example Co Two");
        if (stale) { stale = false; return apiError(409, "stale_version", { version: 4, current: d }); }
        return Response.json({ ...d, version: 4 });
      }
      return url.pathname === "/api/onboarding/o1/" ? Response.json(d) : undefined;
    });
    const name = await screen.findByLabelText("Brand name");
    await user.clear(name);
    await user.type(name, "Example Co Two");
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText(/Someone else changed this/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(requestsOf(fetch).filter((line) => line === "PUT /api/onboarding/o1/brand/")).toHaveLength(2));
  });

  it("after someone else's save the form takes their fields, sends only this person's, and says where both changed one", async () => {
    const first = detail();
    let saved = { ...first, version: 4, brand: { ...first.brand, email: "other@example.test", name_primary: "Their Name" } };
    let latest = first;
    const user = userEvent.setup();
    const bodies: { version: number; values: Record<string, string> }[] = [];
    renderApp("/onboarding/o1", meWith("clients.onboard"), async (request, url) => {
      if (url.pathname === "/api/onboarding/o1/brand/" && request.method === "PUT") {
        const body = (await request.json()) as (typeof bodies)[number];
        bodies.push(body);
        if (body.version < 4) { latest = saved; return apiError(409, "stale_version", { version: 4, current: saved }); }
        saved = { ...saved, version: 5, brand: { ...saved.brand, ...body.values } };
        latest = saved;
        return Response.json(saved);
      }
      return url.pathname === "/api/onboarding/o1/" ? Response.json(latest) : undefined;
    });
    const name = await screen.findByLabelText("Brand name");
    await user.clear(name);
    await user.type(name, "My Name");
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("Brand name: someone else saved “Their Name”. Saving again keeps yours.")).toBeVisible();
    expect(screen.getByDisplayValue("other@example.test")).toBeVisible(); // a field this person did not touch
    expect(name).toHaveValue("My Name");
    await user.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText("Saved. You can leave and come back later.")).toBeVisible();
    expect(bodies).toEqual([{ version: 3, values: { name_primary: "My Name" } }, { version: 4, values: { name_primary: "My Name" } }]);
    expect(saved.brand.email).toBe("other@example.test");
    expect(screen.queryByText(/someone else saved/)).toBeNull();
  });

  it("the finished step offers the download and says that the panel cannot send them itself", async () => {
    const d = detail({ brand_done: true, steps_done: 1 });
    renderApp("/onboarding/o1", meWith("clients.onboard"), (_request, url) => (url.pathname === "/api/onboarding/o1/" ? Response.json(d) : undefined));
    expect(await screen.findByRole("link", { name: "Download the brand files" })).toHaveAttribute("href", "/api/onboarding/o1/brand.zip");
    expect(screen.getByText("The panel cannot send them to the platform by itself yet.")).toBeVisible();
  });

  it("an upload the server refuses shows its sentence under that file", async () => {
    const d = detail();
    const user = userEvent.setup();
    renderApp("/onboarding/o1", meWith("clients.onboard"), async (request, url) => {
      if (url.pathname === "/api/onboarding/o1/assets/logo/" && request.method === "POST") {
        expect(url.search).toBe("?version=3"); // the draft's version travels with the upload
        return apiError(400, "asset_refused", { message: "This SVG contains something that is not allowed (scripts, links to other sites or embedded data)." });
      }
      return url.pathname === "/api/onboarding/o1/" ? Response.json(d) : undefined;
    });
    const input = await screen.findByLabelText("Logo file");
    await user.upload(input, new File(["<svg/>"], "logo.svg", { type: "image/svg+xml" }));
    expect(await screen.findByText(/This SVG contains something that is not allowed/)).toBeInTheDocument();
  });
});

it("every sentence of the wizard has its Arabic", () => {
  const words = [...ALL_CHECK_WORDS, ...Object.values(STEP_WORDS).flatMap((step) => Object.values(step))];
  expect(words.filter((word) => word && !Object.hasOwn(BOARD_AR, word))).toEqual([]);
});
