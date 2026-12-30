import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { toast } from "sonner";

import { apiError, chooseDay, meWith, page } from "@/test/api";
import { renderApp } from "@/test/renderApp";

import type { ClientDetail } from "../fleetApi";

const CLIENT: ClientDetail = {
  id: "c1", name: "Client A", slug: "client-a", kind: "customer", stage: "uat", status: "active", support_policy: "stop",
  support_until: null, contract_start: null, contract_end: null, notes: "", domain: "", version: 1,
  pinned_release: null, pinned_release_tag: null, pin_attention: null,
  update_eligibility: { allowed: true, reason: "support_active" },
  created_at: "2026-12-02T10:00:00Z", updated_at: "2026-12-02T10:00:00Z", contacts: [],
};
const CHECKS = (backup: boolean) => [
  { code: "golive_client_not_active", ok: true }, { code: "client_busy", ok: true }, { code: "golive_no_server", ok: true },
  { code: "golive_server_unproven", ok: true }, { code: "golive_scripts_too_old", ok: true }, { code: "offsite_backup_missing", ok: backup, owner_may_override: true },
];
const SERVER_CHECK = (state: string, failure_code = "") => ({ server: "s1", label: "client-a-1", state, failure_code, checked_at: state === "none" ? null : "2026-12-24T09:00:00Z" });
const STATE = (backup: boolean) => ({ stage: "uat", went_live_at: null, offsite_backup_waived: false, checklist: CHECKS(backup), record: null, server_checks: [SERVER_CHECK("ok")] });
const RUNNING = { state: "running", failure_code: "", created_at: "2026-12-24T10:00:00Z", finished_at: null, servers: [{ server: "s1", label: "client-a-1", state: "running", failure_code: "" }] };
const RECORD = { signed_off_on: "2026-12-15", signoff_note: "ok", offsite_backup: "ok", override_reason: "", actor: "a@x.test", created_at: "2026-12-24T10:05:00Z" };
const ME = (...keys: string[]) => meWith("clients.view", "servers.view", ...keys);

function serve(backup: boolean, client: Partial<ClientDetail> = {}, posted?: (body: unknown) => void) {
  return async (request: Request, url: URL) => {
    if (url.pathname === "/api/clients/c1/" ) return Response.json({ ...CLIENT, ...client });
    if (url.pathname === "/api/clients/c1/go-live/") {
      if (request.method === "POST") { posted?.(await request.json()); return Response.json({ ...STATE(backup), demo_purge: RUNNING }, { status: 202 }); }
      return Response.json(STATE(backup));
    }
    if (url.pathname === "/api/servers/") return Response.json(page([]));
    if (url.pathname === "/api/audit/") return Response.json({ next: null, previous: null, results: [] });
    return undefined;
  };
}

describe("Go live", () => {
  it("no Go live button without clients.go_live", async () => {
    renderApp("/clients/c1", ME(), serve(true));
    expect(await screen.findByRole("heading", { name: "Client A", level: 1 })).toBeVisible();
    expect(screen.queryByRole("button", { name: "Go live" })).toBeNull();
  });

  it("the slug, the sign-off and a passing check list send the request", async () => {
    let body: unknown;
    const user = userEvent.setup();
    renderApp("/clients/c1", ME("clients.go_live"), serve(true, {}, (sent) => { body = sent; }));
    await user.click(await screen.findByRole("button", { name: "Go live" }));
    const dialog = within(await screen.findByRole("dialog"));
    expect(await dialog.findByText("The client is active")).toBeVisible();
    const go = dialog.getByRole("button", { name: "Go live" });
    expect(go).toBeDisabled();
    await user.type(dialog.getByLabelText(/Sign-off note/), "Head teacher signed it off");
    await user.type(dialog.getByLabelText(/Type the client's slug/), "client-a");
    await user.click(dialog.getByRole("button", { name: "UAT sign-off date" }));
    await chooseDay(user, "2026-12-15");
    expect(go).toBeEnabled();
    await user.click(go);
    await vi.waitFor(() => expect(body).toBeDefined());
    expect(body).toMatchObject({ confirm: "client-a", signed_off_on: "2026-12-15", signoff_note: "Head teacher signed it off" });
    expect(body).not.toHaveProperty("override_reason");
  });

  it("a missing off-site backup: a non-Owner cannot waive it", async () => {
    const user = userEvent.setup();
    renderApp("/clients/c1", ME("clients.go_live"), serve(false));
    await user.click(await screen.findByRole("button", { name: "Go live" }));
    const dialog = within(await screen.findByRole("dialog"));
    expect(await dialog.findByText(/Only an Owner may go live without one/)).toBeVisible();
    expect(dialog.queryByRole("checkbox")).toBeNull();
  });

  it("a client that went live without a backup carries the warning badge", async () => {
    renderApp("/clients/c1", ME(), serve(true, { stage: "live", offsite_backup_waived: true }));
    expect(await screen.findByText("Live without off-site backup")).toBeVisible();
  });
});

async function fillSignOff(user: ReturnType<typeof userEvent.setup>, dialog: ReturnType<typeof within>) {
  await user.type(dialog.getByLabelText(/Sign-off note/), "Head teacher signed it off");
  await user.type(dialog.getByLabelText(/Type the client's slug/), "client-a");
  await user.click(dialog.getByRole("button", { name: "UAT sign-off date" }));
  await chooseDay(user, "2026-12-15");
}

describe("Go live: step-up, waiver and refusals", () => {
  it("asks for a fresh code (step-up clients.go_live), then sends the request again", async () => {
    const user = userEvent.setup();
    let proven = false;
    const bodies: unknown[] = [];
    renderApp("/clients/c1", ME("clients.go_live"), async (request, url) => {
      if (url.pathname === "/api/auth/step-up/") { proven = true; return new Response(null, { status: 204 }); }
      if (url.pathname === "/api/clients/c1/go-live/" && request.method === "POST") {
        if (!proven) return apiError(403, "step_up_required", { purpose: "clients.go_live" });
        bodies.push(await request.json());
        return Response.json({ ...STATE(true), stage: "live" });
      }
      return serve(true)(request, url);
    });
    await user.click(await screen.findByRole("button", { name: "Go live" }));
    const dialog = within(await screen.findByRole("dialog", { name: /Go live/ }));
    await dialog.findByText("The client is active");
    await fillSignOff(user, dialog);
    await user.click(dialog.getByRole("button", { name: "Go live" }));
    const stepUp = within(await screen.findByRole("dialog", { name: "Confirm it is you" }));
    expect(stepUp.getByText(/Take a client from UAT to Live/)).toBeVisible();
    await user.type(stepUp.getByLabelText("Authenticator code"), "246810");
    await user.click(stepUp.getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(bodies).toHaveLength(1));
    expect(bodies[0]).toMatchObject({ confirm: "client-a" });
  });

  it("an Owner may waive a missing off-site backup: Go live stays off until the reason is written", async () => {
    const user = userEvent.setup();
    let body: unknown;
    const owner = { ...ME("clients.go_live"), roles: [{ id: "r1", name: "Owner", is_system: true }] };
    renderApp("/clients/c1", owner, serve(false, {}, (sent) => { body = sent; }));
    await user.click(await screen.findByRole("button", { name: "Go live" }));
    const dialog = within(await screen.findByRole("dialog", { name: /Go live/ }));
    await dialog.findByText(/As an Owner you may go live anyway/);
    await fillSignOff(user, dialog);
    const go = dialog.getByRole("button", { name: "Go live" });
    expect(go).toBeDisabled(); // the waiver is not chosen yet
    await user.click(dialog.getByRole("checkbox", { name: "Go live without an off-site backup" }));
    expect(go).toBeDisabled(); // chosen, but no reason yet
    await user.type(dialog.getByLabelText(/Reason/), "The vault is down until Monday");
    expect(go).toBeEnabled();
    await user.click(go);
    await waitFor(() => expect(body).toBeDefined());
    expect(body).toMatchObject({ override_reason: "The vault is down until Monday" });
  });

  it.each([["en", "A server of this client has no verified deployment"], ["ar", "فيه سيرفر للعميل ده مفيهوش نشر متحقَّق منه"]])(
    "a server refusal (golive_server_unproven) is shown in words, in %s", async (language, text) => {
      const user = userEvent.setup();
      renderApp("/clients/c1", { ...ME("clients.go_live"), language: language as "en" | "ar" }, async (request, url) => {
        if (url.pathname === "/api/clients/c1/go-live/" && request.method === "POST") return apiError(409, "golive_server_unproven");
        return serve(true)(request, url);
      });
      await user.click(await screen.findByRole("button", { name: language === "ar" ? "ابدأ التشغيل الفعلي" : "Go live" }));
      const dialog = within(await screen.findByRole("dialog"));
      await dialog.findByRole("list");
      await user.type(dialog.getByRole("textbox", { name: /slug|الـ slug/ }), "client-a");
      await user.type(dialog.getAllByRole("textbox")[0]!, "x");
      await user.click(dialog.getByRole("button", { name: language === "ar" ? "تاريخ موافقة الـ UAT" : "UAT sign-off date" }));
      await chooseDay(user, "2026-12-15");
      await user.click(dialog.getAllByRole("button", { name: language === "ar" ? "ابدأ التشغيل الفعلي" : "Go live" }).at(-1)!);
      expect(await dialog.findByRole("alert")).toHaveTextContent(text);
    });
});

describe("Go live: the button and the form", () => {
  it.each(["live", "archived", "suspended"])("no button for a client that is %s", async (state) => {
    renderApp("/clients/c1", ME("clients.go_live"), serve(true, state === "live" ? { stage: "live" } : { status: state as ClientDetail["status"] }));
    expect(await screen.findByRole("heading", { name: "Client A", level: 1 })).toBeVisible();
    expect(screen.queryByRole("button", { name: "Go live" })).toBeNull();
  });

  it("no button for a person who cannot read servers: the server would refuse", async () => {
    renderApp("/clients/c1", meWith("clients.view", "clients.go_live"), serve(true));
    expect(await screen.findByRole("heading", { name: "Client A", level: 1 })).toBeVisible();
    expect(screen.queryByRole("button", { name: "Go live" })).toBeNull();
  });

  it("a sign-off date in the future is refused in the form", async () => {
    const user = userEvent.setup();
    renderApp("/clients/c1", ME("clients.go_live"), serve(true));
    await user.click(await screen.findByRole("button", { name: "Go live" }));
    const dialog = within(await screen.findByRole("dialog"));
    await dialog.findByText("The client is active");
    await user.type(dialog.getByLabelText(/Sign-off note/), "ok");
    await user.type(dialog.getByLabelText(/Type the client's slug/), "client-a");
    await user.click(dialog.getByRole("button", { name: "UAT sign-off date" }));
    await chooseDay(user, "2050-01-01");
    expect(dialog.getByText("The sign-off date cannot be in the future.")).toBeVisible();
    expect(dialog.getByRole("button", { name: "Go live" })).toBeDisabled();
  });

  it.each([["server_busy", "استنى لما تخلص"], ["host_hold", "أقل من ساعة"], ["golive_running", "بتمسح الداتا التجريبية"], ["reader_required", "تشوف العملاء والسيرفرات"]])(
    "the refusal %s reads in Arabic", async (code, text) => {
      const user = userEvent.setup();
      renderApp("/clients/c1", { ...ME("clients.go_live"), language: "ar" }, async (request, url) => (
        url.pathname === "/api/clients/c1/go-live/" && request.method === "POST" ? apiError(409, code) : serve(true)(request, url)));
      await user.click(await screen.findByRole("button", { name: "ابدأ التشغيل الفعلي" }));
      const dialog = within(await screen.findByRole("dialog"));
      await dialog.findByRole("list");
      await user.type(dialog.getByRole("textbox", { name: /slug/ }), "client-a");
      await user.type(dialog.getAllByRole("textbox")[0]!, "x");
      await user.click(dialog.getByRole("button", { name: "تاريخ موافقة الـ UAT" }));
      await chooseDay(user, "2026-12-15");
      await user.click(dialog.getByRole("button", { name: "ابدأ التشغيل الفعلي" }));
      expect(await dialog.findByRole("alert")).toHaveTextContent(text);
    });
});

describe("Go live: the servers' own check", () => {
  const unproven = (over: object) => ({ ...STATE(true), checklist: CHECKS(true).map((check) => (check.code === "golive_scripts_too_old" ? { ...check, ok: false } : check)), ...over });
  const open = async (user: ReturnType<typeof userEvent.setup>) => {
    await user.click(await screen.findByRole("button", { name: "Go live" }));
    const dialog = within(await screen.findByRole("dialog"));
    await dialog.findByText("The client is active");
    await fillSignOff(user, dialog);
    return dialog;
  };
  const go = (dialog: ReturnType<typeof within>) => dialog.getByRole("button", { name: "Go live" });

  it("a server that has not proven it keeps Go live off, for an Owner too", async () => {
    const user = userEvent.setup();
    const owner = { ...ME("clients.go_live"), roles: [{ id: "r1", name: "Owner", is_system: true }] };
    renderApp("/clients/c1", owner, async (request, url) => (url.pathname === "/api/clients/c1/go-live/" ? Response.json(unproven({ server_checks: [SERVER_CHECK("failed", "scripts_too_old")] })) : serve(true)(request, url)));
    const dialog = await open(user);
    expect(dialog.getByText(/scripts are too old for go-live/)).toBeVisible();
    expect(go(dialog)).toBeDisabled();
    expect(dialog.queryByRole("checkbox")).toBeNull(); // nothing to waive
  });

  it("a panel server that does not know the check at all keeps Go live off and says why", async () => {
    const user = userEvent.setup();
    const old = { ...STATE(true), checklist: CHECKS(true).filter((check) => check.code !== "golive_scripts_too_old"), server_checks: undefined };
    renderApp("/clients/c1", ME("clients.go_live"), async (request, url) => (url.pathname === "/api/clients/c1/go-live/" ? Response.json(old) : serve(true)(request, url)));
    const dialog = await open(user);
    expect(dialog.getByText(/so go live is off/)).toBeVisible();
    expect(go(dialog)).toBeDisabled();
  });

  it("Check the servers asks once, follows the answer, and then Go live opens", async () => {
    const user = userEvent.setup();
    let asked = 0; let gets = 0;
    renderApp("/clients/c1", ME("clients.go_live"), async (request, url) => {
      if (url.pathname === "/api/clients/c1/go-live/check/") { asked += 1; return Response.json({}, { status: 202 }); }
      if (url.pathname !== "/api/clients/c1/go-live/") return serve(true)(request, url);
      if (!asked) return Response.json(unproven({ server_checks: [SERVER_CHECK("none")] }));
      gets += 1;
      return Response.json(gets === 1 ? unproven({ server_checks: [SERVER_CHECK("running")] }) : STATE(true));
    });
    const dialog = await open(user);
    expect(dialog.getByText("Not checked yet")).toBeVisible();
    await user.click(dialog.getByRole("button", { name: "Check the servers" }));
    expect(await dialog.findByText("Checking now")).toBeVisible();
    expect(await dialog.findByText("Ready", {}, { timeout: 10000 })).toBeVisible();
    await waitFor(() => expect(go(dialog)).toBeEnabled());
    expect(asked).toBe(1);
  }, 15000);

  it("a lost check never says that data was removed", async () => {
    const user = userEvent.setup();
    renderApp("/clients/c1", ME("clients.go_live"), async (request, url) => (url.pathname === "/api/clients/c1/go-live/" ? Response.json(unproven({ server_checks: [SERVER_CHECK("failed", "lost")] })) : serve(true)(request, url)));
    const dialog = await open(user);
    expect(dialog.getByText("The server did not answer. Nothing was changed on it.")).toBeVisible();
  });
});

describe("Go live: the demo data", () => {
  async function openAndSubmit(user: ReturnType<typeof userEvent.setup>) {
    await user.click(await screen.findByRole("button", { name: "Go live" }));
    const dialog = within(await screen.findByRole("dialog"));
    await dialog.findByText("The client is active");
    await user.type(dialog.getByLabelText(/Sign-off note/), "ok");
    await user.type(dialog.getByLabelText(/Type the client's slug/), "client-a");
    await user.click(dialog.getByRole("button", { name: "UAT sign-off date" }));
    await chooseDay(user, "2026-12-15");
    await user.click(dialog.getByRole("button", { name: "Go live" }));
  }

  it("the server answers 202 'started': the dialog shows the demo-data removal, not 'live', then closes when the record exists", async () => {
    const user = userEvent.setup();
    let posted = false;
    let gets = 0;
    renderApp("/clients/c1", ME("clients.go_live"), async (request, url) => {
      if (url.pathname === "/api/clients/c1/go-live/") {
        if (request.method === "POST") { posted = true; return Response.json({ ...STATE(true), demo_purge: RUNNING }, { status: 202 }); }
        if (!posted) return Response.json(STATE(true));
        gets += 1;
        return gets < 2
          ? Response.json({ ...STATE(true), demo_purge: RUNNING })
          : Response.json({ ...STATE(true), stage: "live", went_live_at: "2026-12-24T10:05:00Z", checklist: [], record: RECORD, demo_purge: { ...RUNNING, state: "done" } });
      }
      return serve(true)(request, url);
    });
    await openAndSubmit(user);
    const dialog = within(await screen.findByRole("dialog"));
    expect(await dialog.findByText("Removing the demo data from the client's servers…")).toBeVisible();
    expect(dialog.getByText("client-a-1")).toBeVisible();
    expect(dialog.queryByText("Client is live")).toBeNull();
    await vi.waitFor(() => expect(screen.queryByRole("dialog")).toBeNull(), { timeout: 8000 });
  }, 15000);

  it("a failed purge shows why the client is still in UAT and lets the person try again", async () => {
    const user = userEvent.setup();
    renderApp("/clients/c1", ME("clients.go_live"), async (request, url) => {
      if (url.pathname === "/api/clients/c1/go-live/" && request.method === "GET") {
        return Response.json({ ...STATE(true), demo_purge: { ...RUNNING, state: "failed", failure_code: "some_new_reason", finished_at: "2026-12-24T10:03:00Z" } });
      }
      return serve(true)(request, url);
    });
    await user.click(await screen.findByRole("button", { name: "Go live" }));
    const dialog = within(await screen.findByRole("dialog"));
    expect(await dialog.findByRole("alert")).toHaveTextContent(/still in UAT/);
    expect(dialog.getByRole("alert")).toHaveTextContent("some_new_reason"); // an unlisted code reads as the general sentence with the code in it
    expect(dialog.getByLabelText(/Type the client's slug/)).toBeVisible();
  });

  it("opened in the middle of a go-live: progress, no form", async () => {
    const user = userEvent.setup();
    renderApp("/clients/c1", ME("clients.go_live"), async (request, url) => {
      if (url.pathname === "/api/clients/c1/go-live/" && request.method === "GET") return Response.json({ ...STATE(true), demo_purge: RUNNING });
      return serve(true)(request, url);
    });
    await user.click(await screen.findByRole("button", { name: "Go live" }));
    const dialog = within(await screen.findByRole("dialog"));
    expect(await dialog.findByText("Removing the demo data from the client's servers…")).toBeVisible();
    expect(dialog.queryByLabelText(/Type the client's slug/)).toBeNull();
  });

  afterEach(() => { vi.restoreAllMocks(); });

  /** A go-live that runs for `runs` answers, then ends as `end`; the client itself turns Live with the record. */
  function serveRun(end: object, runs = 1, from: object = STATE(true)) {
    let posts = 0; let gets = 0; let live = false;
    const handler = async (request: Request, url: URL) => {
      if (url.pathname === "/api/clients/c1/") return Response.json({ ...CLIENT, stage: live ? "live" : "uat" });
      if (url.pathname !== "/api/clients/c1/go-live/") return serve(true)(request, url);
      if (request.method === "POST") { posts += 1; return Response.json({ ...STATE(true), demo_purge: RUNNING }, { status: 202 }); }
      if (!posts && !("demo_purge" in from && (from.demo_purge as { state: string }).state === "running")) return Response.json(from);
      gets += 1;
      if (gets <= runs) return Response.json({ ...STATE(true), demo_purge: RUNNING });
      live = "record" in end && end.record !== null;
      return Response.json(end);
    };
    return { handler, posts: () => posts };
  }
  const LIVE = { ...STATE(true), stage: "live", went_live_at: "2026-12-24T10:05:00Z", checklist: [], record: RECORD, demo_purge: { ...RUNNING, state: "done" } };

  it("when it ends, the page itself says Live and the button is gone, also when the window was closed meanwhile", async () => {
    const user = userEvent.setup();
    const told = vi.spyOn(toast, "success");
    renderApp("/clients/c1", ME("clients.go_live"), serveRun(LIVE).handler);
    await openAndSubmit(user);
    const dialog = within(await screen.findByRole("dialog"));
    await dialog.findByText("Removing the demo data from the client's servers…");
    await user.click(dialog.getAllByRole("button", { name: "Close" })[0]!);
    await vi.waitFor(() => expect(screen.queryByRole("button", { name: "Go live" })).toBeNull(), { timeout: 10000 });
    expect(told.mock.calls.filter(([text]) => text === "Client is live")).toHaveLength(1);
    expect(screen.queryByText("UAT")).toBeNull();
  }, 20000);

  it("the watch goes on from the Money tab, whose header has its own buttons", async () => {
    const user = userEvent.setup();
    const told = vi.spyOn(toast, "success");
    const run = serveRun(LIVE, 2);
    renderApp("/clients/c1", ME("clients.go_live", "finance.view"), run.handler);
    await openAndSubmit(user);
    const dialog = within(await screen.findByRole("dialog"));
    await dialog.findByText("Removing the demo data from the client's servers…");
    await user.click(dialog.getAllByRole("button", { name: "Close" })[0]!);
    await user.click(await screen.findByRole("tab", { name: "Money" }));
    expect(screen.queryByRole("button", { name: "Go live" })).toBeNull();
    await vi.waitFor(() => expect(told).toHaveBeenCalledWith("Client is live"), { timeout: 12000 });
    await user.click(screen.getByRole("tab", { name: "Overview" }));
    await vi.waitFor(() => expect(screen.queryByText("UAT")).toBeNull());
    expect(screen.queryByRole("button", { name: "Go live" })).toBeNull();
  }, 25000);

  it("each opening reads the checks again", async () => {
    const user = userEvent.setup();
    let busy = true;
    renderApp("/clients/c1", ME("clients.go_live"), async (request, url) => (url.pathname === "/api/clients/c1/go-live/"
      ? Response.json({ ...STATE(true), checklist: CHECKS(true).map((check) => (check.code === "client_busy" ? { ...check, ok: !busy } : check)) }) : serve(true)(request, url)));
    await user.click(await screen.findByRole("button", { name: "Go live" }));
    expect(await screen.findByLabelText("Failed")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    busy = false;
    await user.click(await screen.findByRole("button", { name: "Go live" }));
    await waitFor(() => expect(screen.queryByLabelText("Failed")).toBeNull());
    expect(screen.getAllByLabelText("Passed")).toHaveLength(6);
  });

  it.each(["lost", "no_backup_id", "worker_error", "unexpected_result", "a_code_from_later"])("a failure that is not known to come before the deletion (%s) says the data may be gone, also when another server failed first", async (code) => {
    const user = userEvent.setup();
    const row = RUNNING.servers[0]!;
    const failed = { ...RUNNING, state: "failed", failure_code: "not_uat", servers: [{ ...row, state: "failed", failure_code: "not_uat" }, { ...row, server: "s2", label: "client-a-2", state: "failed", failure_code: code }] };
    renderApp("/clients/c1", ME("clients.go_live"), serveRun({}, 0, { ...STATE(true), demo_purge: failed }).handler);
    await user.click(await screen.findByRole("button", { name: "Go live" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Demo data may already be gone from a server");
  });

  it("a refusal from before the deletion does not claim that data may be gone", async () => {
    const user = userEvent.setup();
    const failed = { ...RUNNING, state: "failed", failure_code: "host_hold", servers: [{ ...RUNNING.servers[0]!, state: "failed", failure_code: "host_hold" }] };
    renderApp("/clients/c1", ME("clients.go_live"), serveRun({}, 0, { ...STATE(true), demo_purge: failed }).handler);
    await user.click(await screen.findByRole("button", { name: "Go live" }));
    expect(await screen.findByRole("alert")).not.toHaveTextContent(/gone|removed/);
  });

  it.each([["is still on its way", "hang", "Reading the checks again…"], ["failed", "fail", "The checks could not be loaded"]])("reopened while the new read %s: the old passing checks do not allow Go live", async (_name, how, text) => {
    const user = userEvent.setup();
    let gets = 0;
    renderApp("/clients/c1", ME("clients.go_live"), async (request, url) => {
      if (url.pathname !== "/api/clients/c1/go-live/") return serve(true)(request, url);
      gets += 1;
      if (gets === 1) return Response.json(STATE(true));
      return how === "hang" ? new Promise<Response>(() => {}) : apiError(500, "server_error");
    });
    await user.click(await screen.findByRole("button", { name: "Go live" }));
    await within(await screen.findByRole("dialog")).findByText("The client is active");
    await user.click(screen.getByRole("button", { name: "Cancel" }));
    await user.click(await screen.findByRole("button", { name: "Go live" }));
    const dialog = within(await screen.findByRole("dialog"));
    await fillSignOff(user, dialog);
    expect(await dialog.findByText(text)).toBeVisible();
    expect(dialog.getByRole("button", { name: "Go live" })).toBeDisabled();
  });

  it("opened in the middle by another person, the end is told too", async () => {
    const user = userEvent.setup();
    const told = vi.spyOn(toast, "success");
    renderApp("/clients/c1", ME("clients.go_live"), serveRun(LIVE, 1, { ...STATE(true), demo_purge: RUNNING }).handler);
    await user.click(await screen.findByRole("button", { name: "Go live" }));
    await vi.waitFor(() => expect(told).toHaveBeenCalledWith("Client is live"), { timeout: 10000 });
    await vi.waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
  }, 20000);

  it("a run that failed after the removal says that the data is gone, never that it could not be removed", async () => {
    const user = userEvent.setup();
    const failed = { ...RUNNING, state: "failed", failure_code: "offsite_backup_missing", servers: [{ ...RUNNING.servers[0], state: "done", deleted: { "accounts.user": 12 } }] };
    renderApp("/clients/c1", ME("clients.go_live"), serveRun({}, 0, { ...STATE(true), demo_purge: failed }).handler);
    await user.click(await screen.findByRole("button", { name: "Go live" }));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Demo data was already removed from at least one server.");
    expect(alert).not.toHaveTextContent(/could not be removed/);
  });

  it("a second try after a failure is sent once: the progress takes the form's place with the answer", async () => {
    const user = userEvent.setup();
    const failed = { ...STATE(true), demo_purge: { ...RUNNING, state: "failed", failure_code: "timeout" } };
    const run = serveRun(LIVE, 50, failed);
    renderApp("/clients/c1", ME("clients.go_live"), run.handler);
    await openAndSubmit(user);
    const dialog = within(await screen.findByRole("dialog"));
    expect(await dialog.findByText("Removing the demo data from the client's servers…")).toBeVisible();
    expect(dialog.queryByRole("button", { name: "Go live" })).toBeNull();
    expect(run.posts()).toBe(1);
  });

  it.each([["ready", "Checked, waiting for the other servers"], ["purged", "Demo data removed"], ["queued", "Waiting for its turn"]])("a server that is %s says so, never that its data is being removed", async (state, text) => {
    const user = userEvent.setup();
    const run = { ...RUNNING, servers: [{ ...RUNNING.servers[0], state }] };
    renderApp("/clients/c1", ME("clients.go_live"), async (request, url) => (url.pathname === "/api/clients/c1/go-live/" ? Response.json({ ...STATE(true), demo_purge: run }) : serve(true)(request, url)));
    await user.click(await screen.findByRole("button", { name: "Go live" }));
    const dialog = within(await screen.findByRole("dialog"));
    expect(await dialog.findByText(text)).toBeVisible();
    expect(dialog.queryByText("Working")).toBeNull();
  });

  it("a state that could not be loaded again keeps the progress and says so", async () => {
    const user = userEvent.setup();
    let gets = 0;
    renderApp("/clients/c1", ME("clients.go_live"), async (request, url) => {
      if (url.pathname !== "/api/clients/c1/go-live/") return serve(true)(request, url);
      gets += 1;
      return gets === 1 ? Response.json({ ...STATE(true), demo_purge: RUNNING }) : apiError(500, "server_error");
    });
    await user.click(await screen.findByRole("button", { name: "Go live" }));
    const dialog = within(await screen.findByRole("dialog"));
    expect(await dialog.findByText(/The latest state could not be loaded/, {}, { timeout: 10000 })).toBeVisible();
    expect(dialog.getByText("client-a-1")).toBeVisible();
  }, 15000);
});
