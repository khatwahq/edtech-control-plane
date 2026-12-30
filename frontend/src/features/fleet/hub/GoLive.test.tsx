import { cleanup, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { toast } from "sonner";

import { describePurgeCode } from "@/features/deployments/codes";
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
      await user.click(dialog.getByRole("button", { name: language === "ar" ? "تاريخ موافقة التجربة" : "UAT sign-off date" }));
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
      await user.click(dialog.getByRole("button", { name: "تاريخ موافقة التجربة" }));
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
    expect(dialog.getByText("The server did not answer. The check itself changes nothing on it.")).toBeVisible();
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
    expect(await dialog.findByText("Getting the client's servers ready to go live…")).toBeVisible();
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
    expect(await dialog.findByText("Getting the client's servers ready to go live…")).toBeVisible();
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
    await dialog.findByText("Getting the client's servers ready to go live…");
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
    await dialog.findByText("Getting the client's servers ready to go live…");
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

  /** A server's part of an attempt, as backend deployments.purge.data gives it. */
  const ROW = (label: string, extra: object = {}) => ({ server: label, label, state: "failed", failure_code: "", planned: {}, deleted: {}, kept: 0, backup_id: "", may_have_removed: false, ...extra });
  const APPLIED = ROW("srv-a", { state: "done", deleted: { "courses.course": 3 }, backup_id: "b1" });
  const STOPPED = { en: "The last go-live stopped. The client is still in UAT, and you can try again.", ar: "آخر محاولة وقفت. العميل لسه في التجربة، وتقدر تحاول تاني." };

  /** The headline and each server's line of a failed attempt, without the invisible direction marks. */
  async function failure(language: "en" | "ar", code: string, servers: object[], demo_data_removed?: string) {
    const purge = { ...RUNNING, state: "failed", failure_code: code, servers };
    renderApp("/clients/c1", { ...ME("clients.go_live"), language }, serveRun({}, 0, { ...STATE(true), demo_data_removed, demo_purge: purge }).handler);
    await userEvent.setup().click(await screen.findByRole("button", { name: language === "ar" ? "ابدأ التشغيل الفعلي" : "Go live" }));
    const alert = await screen.findByRole("alert");
    const plain = (node: Element) => node.textContent!.replace(/[\u2066-\u2069\u200f\u2060]/g, "");
    return { headline: plain(alert.querySelector("p")!), rows: within(alert).queryAllByRole("listitem").map(plain) };
  }

  it.each([
    ["one server fails before anything", "backup_failed", [ROW("srv-a", { failure_code: "backup_failed" })], "no",
      "No demo data was removed.", ["srv-aThe database backup failed, so this attempt deleted nothing on this server."],
      "مفيش داتا تجريبية اتمسحت.", ["srv-aالنسخة الاحتياطية لقاعدة البيانات فشلت، فالمحاولة دي ما حذفتش حاجة من السيرفر ده."]],
    ["one removed its data, the other failed", "backup_failed", [APPLIED, ROW("srv-b", { failure_code: "backup_failed" })], "yes",
      "This attempt removed demo data from: srv-a.", ["srv-aDemo data removed", "srv-bThe database backup failed, so this attempt deleted nothing on this server."],
      "المحاولة دي مسحت الداتا التجريبية من: srv-a.", ["srv-aالداتا التجريبية اتمسحت", "srv-bالنسخة الاحتياطية لقاعدة البيانات فشلت، فالمحاولة دي ما حذفتش حاجة من السيرفر ده."]],
    ["one may have removed it, the other failed", "lost", [ROW("srv-a", { failure_code: "lost", may_have_removed: true }), ROW("srv-b", { failure_code: "backup_failed" })], "maybe",
      "This attempt may have removed demo data from: srv-a. The panel cannot be sure.", ["srv-aThe SSH session with this server was lost. Asking for go-live again checks it first.", "srv-bThe database backup failed, so this attempt deleted nothing on this server."],
      "المحاولة دي يمكن تكون مسحت الداتا التجريبية من: srv-a. اللوحة مش قادرة تتأكد.", ["srv-aاتقطع اتصال الـ SSH بالسيرفر ده. لما تطلب الانتقال تاني هيتفحص الأول.", "srv-bالنسخة الاحتياطية لقاعدة البيانات فشلت، فالمحاولة دي ما حذفتش حاجة من السيرفر ده."]],
    ["one removed it, the other may have", "lost", [APPLIED, ROW("srv-b", { failure_code: "lost", may_have_removed: true })], "yes",
      "This attempt removed demo data from: srv-a. It may also have removed demo data from: srv-b.", ["srv-aDemo data removed", "srv-bThe SSH session with this server was lost. Asking for go-live again checks it first."],
      "المحاولة دي مسحت الداتا التجريبية من: srv-a. ويمكن تكون مسحتها كمان من: srv-b.", ["srv-aالداتا التجريبية اتمسحت", "srv-bاتقطع اتصال الـ SSH بالسيرفر ده. لما تطلب الانتقال تاني هيتفحص الأول."]],
    ["an earlier attempt removed it, this one stopped at the checks", "unreachable", [ROW("srv-a", { failure_code: "aborted" }), ROW("srv-b", { failure_code: "unreachable" })], "yes",
      "This attempt removed no demo data, but an earlier one already removed it from at least one server.", ["srv-aNot finished on this server: the go-live stopped before its turn.", "srv-bThe server could not be reached."],
      "المحاولة دي ما مسحتش داتا تجريبية، بس محاولة قبلها مسحتها من سيرفر واحد على الأقل.", ["srv-aما كملش على السيرفر ده: المحاولة وقفت قبل دوره.", "srv-bمقدرناش نوصل للسيرفر."]],
    ["a server refuses because of real usage", "real_usage", [ROW("srv-a", { failure_code: "real_usage" })], "no",
      "No demo data was removed.", ["srv-aRemoving the demo data would also delete something a real person did on this server, so the server refused the removal."],
      "مفيش داتا تجريبية اتمسحت.", ["srv-aمسح البيانات التجريبية كان هيمسح معاه حاجة عملها شخص حقيقي على السيرفر ده، فالسيرفر رفض الحذف."]],
    ["the client's servers changed after one removed its data", "servers_changed", [APPLIED, ROW("srv-b", { state: "done" })], "yes",
      "The client's servers changed during the go-live. Ask for go-live again. This attempt removed demo data from: srv-a.", ["srv-aDemo data removed", "srv-bNo demo data on it"],
      "سيرفرات العميل اتغيرت أثناء المحاولة. اطلب الانتقال للايف تاني. المحاولة دي مسحت الداتا التجريبية من: srv-a.", ["srv-aالداتا التجريبية اتمسحت", "srv-bمفيش عليه داتا تجريبية"]],
  ] as const)("a failed attempt: %s", async (_case, code, servers, overall, en, enRows, ar, arRows) => {
    expect(await failure("en", code, [...servers], overall)).toEqual({ headline: `${STOPPED.en} ${en}`, rows: enRows });
    cleanup();
    expect(await failure("ar", code, [...servers], overall)).toEqual({ headline: `${STOPPED.ar} ${ar}`, rows: arRows });
  });

  const HALF = [ROW("srv-a", { state: "done", marked_live: "yes" }), ROW("srv-b", { failure_code: "unreachable", marked_live: "no" })];
  it.each([
    ["one of two is live", HALF, "Servers live: 1 of 2. The client stays in UAT until the rest are live too. Press “Continue” to finish: a live server is not changed again.", ["srv-aMarked live", "srv-bThe server could not be reached."],
      "السيرفرات اللي بقت لايف: 1 من 2. العميل هيفضل في التجربة لحد ما الباقي يبقى لايف. دوس «كمّل» علشان تخلّص: السيرفر اللي بقى لايف مش هيتغيّر تاني.", ["srv-aبقى لايف", "srv-bمقدرناش نوصل للسيرفر."]],
    ["both are live, the client is not", [HALF[0]!, ROW("srv-b", { state: "done", marked_live: "yes" })], "The servers of the last go-live are live, but the client is still in UAT. Press “Continue” to check all of the client's servers and finish.", ["srv-aMarked live", "srv-bMarked live"],
      "السيرفرات اللي كانت في آخر محاولة بقت لايف، بس العميل لسه في التجربة. دوس «كمّل» علشان نفحص كل سيرفرات العميل ونخلّص.", ["srv-aبقى لايف", "srv-bبقى لايف"]],
    ["live since an earlier attempt, though this one stopped before its turn", [ROW("srv-a", { failure_code: "aborted", marked_live: "yes" }), HALF[1]!], "Servers live: 1 of 2.", ["srv-aMarked live", "srv-bThe server could not be reached."],
      "السيرفرات اللي بقت لايف: 1 من 2.", ["srv-aبقى لايف", "srv-bمقدرناش نوصل للسيرفر."]],
    ["a live server is what stopped the retry, and it says why", [ROW("srv-a", { failure_code: "scripts_too_old", marked_live: "yes" }), ROW("srv-b", { failure_code: "aborted", marked_live: "no" })], "Servers live: 1 of 2.",
      [`srv-aMarked live${describePurgeCode("scripts_too_old", "en")}`, "srv-bNot finished on this server: the go-live stopped before its turn."],
      "السيرفرات اللي بقت لايف: 1 من 2.", [`srv-aبقى لايف${describePurgeCode("scripts_too_old", "ar")}`, "srv-bما كملش على السيرفر ده: المحاولة وقفت قبل دوره."]],
    ["nobody knows whether one is live", [ROW("srv-a", { failure_code: "lost", marked_live: "maybe" }), HALF[1]!], "The last go-live stopped. The client is still in UAT. Press “Continue” to check the servers again and finish. Not sure yet whether these are live: srv-a.", ["srv-aThe SSH session with this server was lost. Asking for go-live again checks it first.", "srv-bThe server could not be reached."],
      "آخر محاولة وقفت. العميل لسه في التجربة. دوس «كمّل» علشان نفحص السيرفرات تاني ونخلّص. لسه مش مؤكد إذا كانت دي بقت لايف: srv-a.", ["srv-aاتقطع اتصال الـ SSH بالسيرفر ده. لما تطلب الانتقال تاني هيتفحص الأول.", "srv-bمقدرناش نوصل للسيرفر."]],
  ])("half done: %s, and the button continues", async (_case, servers, en, enRows, ar, arRows) => {
    const first = await failure("en", "unreachable", servers, "yes");
    expect(first.headline.startsWith(en)).toBe(true);
    expect(first.rows).toEqual(enRows);
    expect(screen.getByRole("button", { name: "Continue" })).toBeDisabled(); // the slug and the sign-off are asked again
    cleanup();
    const second = await failure("ar", "unreachable", servers, "yes");
    expect(second.headline.startsWith(ar)).toBe(true);
    expect(second.rows).toEqual(arRows);
    expect(screen.getByRole("button", { name: "كمّل" })).toBeDisabled();
  });

  it.each([
    ["it confirmed the removal", { applied: true }, /This attempt removed demo data from: srv-a\./],
    ["it refused, though a backup was taken", { applied: false, backup_id: "b1", failure_code: "users_would_change" }, /^((?!removed demo data from|may have removed).)*$/],
    ["its answer was lost", { applied: false, may_have_removed: true, failure_code: "timeout" }, /may have removed demo data from: srv-a/],
  ])("the server's own word on its data comes first: %s", async (_case, said, text) => {
    expect((await failure("en", "unreachable", [ROW("srv-a", said), ROW("srv-b", { applied: false, failure_code: "unreachable" })], "maybe")).headline).toMatch(text);
  });

  it("a server that came while the go-live ran is not counted as live, and the reason says so", async () => {
    const { headline } = await failure("en", "servers_changed", [ROW("srv-a", { state: "done", marked_live: "yes" })], "no");
    expect(headline).toMatch(/^The servers of the last go-live are live.*check all of the client's servers and finish\. The client's servers changed during the go-live\./);
    expect(headline).not.toMatch(/All of/);
  });

  it("a check that finds a server live changes what is said, with no new go-live", async () => {
    const user = userEvent.setup();
    const purge = (marked_live: string) => ({ ...RUNNING, state: "failed", failure_code: "unreachable", servers: [ROW("srv-a", { failure_code: "lost", marked_live, applied: true }), ROW("srv-b", { failure_code: "unreachable", marked_live: "no", applied: false })] });
    const checks = (state: string) => ["srv-a", "srv-b"].map((label) => ({ server: label, label, state, failure_code: "", checked_at: null }));
    let asked = 0;
    renderApp("/clients/c1", ME("clients.go_live"), async (request, url) => {
      if (!url.pathname.startsWith("/api/clients/c1/go-live/")) return serve(true)(request, url);
      const running = { ...STATE(true), server_checks: checks("running"), demo_purge: purge("maybe") };
      if (request.method === "POST") { asked = 1; return Response.json(running, { status: 202 }); }
      if (!asked) return Response.json({ ...STATE(true), server_checks: checks("none"), demo_purge: purge("maybe") });
      return Response.json(asked++ < 2 ? running : { ...STATE(true), server_checks: checks("ok"), demo_purge: purge("yes") });
    });
    await user.click(await screen.findByRole("button", { name: "Go live" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/Not sure yet whether these are live/);
    await user.click(screen.getByRole("button", { name: "Check the servers" }));
    await vi.waitFor(() => expect(screen.getByRole("alert")).toHaveTextContent(/Servers live: .?1.? of .?2/), { timeout: 12000 });
    expect(screen.getByRole("alert")).not.toHaveTextContent(/Not sure yet/);
  }, 20000);

  it("a server without a name has words in its line", async () => {
    expect((await failure("en", "unreachable", [ROW("", { failure_code: "unreachable" })], "no")).rows).toEqual(["a server without a nameThe server could not be reached."]);
  });

  it("a server's name in the sentence does not break at its hyphens", async () => {
    await failure("ar", "unreachable", HALF.map((row) => ({ ...row, deleted: { "courses.course": 1 }, backup_id: "b" })), "yes");
    expect(screen.getByRole("alert").querySelector("p")!.textContent).toContain("\u200f\u2068srv\u2060-\u2060a\u2069، \u2068srv\u2060-\u2060b\u2069");
  });

  it.each([["the panel does not say it", {}], ["it is certain that none is", { marked_live: "no" }]])("a server that is done is not called live when %s", async (_case, said) => {
    const { headline, rows } = await failure("en", "servers_changed", [ROW("srv-a", { state: "done", ...said }), ROW("srv-b", { failure_code: "unreachable", ...said })], "no");
    expect(`${headline} ${rows.join(" ")}`).not.toMatch(/Servers live|Marked live|are live/);
    expect(screen.queryByRole("button", { name: "Continue" })).toBeNull();
  });

  it("while it runs, each server says what its dry run found and which one is live", async () => {
    const servers = [ROW("srv-a", { state: "ready", planned: { "courses.course": 12, "exams.exam": 30 } }), ROW("srv-b", { state: "ready" }), ROW("srv-c", { state: "done", marked_live: "yes" })];
    renderApp("/clients/c1", ME("clients.go_live"), async (request, url) => (url.pathname === "/api/clients/c1/go-live/" ? Response.json({ ...STATE(true), demo_purge: { ...RUNNING, servers } }) : serve(true)(request, url)));
    await userEvent.setup().click(await screen.findByRole("button", { name: "Go live" }));
    const list = within(within(await screen.findByRole("status")).getByRole("list"));
    expect(list.getAllByRole("listitem").map((item) => item.textContent)).toEqual(["srv-aChecked. Demo rows to remove: 42", "srv-bChecked, waiting for the other servers", "srv-cMarked live"]);
  });

  it.each([
    ["what earlier attempts did is not known", [ROW("srv-a", { failure_code: "busy" })], undefined, /This attempt removed no demo data, but an earlier one may have/],
    ["the panel says a word from later", [ROW("srv-a", { failure_code: "busy" })], "a_word_from_later", /an earlier one may have: the panel cannot be sure/],
    ["an older panel says nothing of its servers' data", [{ server: "s1", label: "srv-a", state: "failed", failure_code: "busy" }], "yes", /may have removed demo data from: srv-a.*already removed from at least one server/],
    ["it removed the data and then stopped", [ROW("srv-a", { failure_code: "users_would_change", deleted: { "courses.course": 3 }, backup_id: "b1" })], "yes", /This attempt removed demo data from: srv-a/],
    ["the backup is there but not what was deleted", [ROW("srv-a", { failure_code: "timeout", backup_id: "b1" })], "yes", /may have removed demo data from: srv-a/],
    ["the server has no name", [ROW("", { failure_code: "users_would_change", deleted: { "courses.course": 3 }, backup_id: "b1" })], "yes", /This attempt removed demo data from: a server without a name/],
    ["it has no servers", [], "maybe", /Demo data may already be gone from a server: the panel cannot be sure/],
  ])("a failed attempt never says that nothing was removed when %s", async (_case, servers, overall, text) => {
    const { headline } = await failure("en", "busy", servers, overall);
    expect(headline).toMatch(text);
    expect(headline).not.toContain("No demo data was removed.");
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

  it("a second try after a failure is sent once: the progress takes the form's place with the answer", async () => {
    const user = userEvent.setup();
    const failed = { ...STATE(true), demo_purge: { ...RUNNING, state: "failed", failure_code: "timeout" } };
    const run = serveRun(LIVE, 50, failed);
    renderApp("/clients/c1", ME("clients.go_live"), run.handler);
    await openAndSubmit(user);
    const dialog = within(await screen.findByRole("dialog"));
    expect(await dialog.findByText("Getting the client's servers ready to go live…")).toBeVisible();
    expect(dialog.queryByRole("button", { name: "Go live" })).toBeNull();
    expect(run.posts()).toBe(1);
  });

  it.each([["ready", "Checked, waiting for the other servers"], ["purged", "No demo data left, waiting for the other servers"], ["queued", "Waiting for its turn"]])("a server that is %s says so, never that its data is being removed", async (state, text) => {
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
