import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import type { PrepareRun, PrepareStage, PrepareView } from "@/features/fleet/prepareApi";
import { PREPARE_FAILURE_TEXT, prepareFailureText } from "@/features/fleet/prepareCodes";
import { BOARD_AR } from "@/i18n/designBoards";
import { apiError, meWith, page } from "@/test/api";
import { renderApp } from "@/test/renderApp";

import { ALL_REFUSALS } from "./wizardSteps";

const PIN = `SHA256:${"Ab3".repeat(14)}x`;
const OWNER = { ...meWith("clients.onboard", "servers.view"), roles: [{ id: "r0", name: "Owner", is_system: true }] };
const STEPS = ["client", "server_confirm", "prepare", "deploy"];
const setup = (at: string) => ({ id: "o1", client: { id: "c1", name: "Example Co", slug: "example-co" }, resume_step: at, version: 3, steps_total: 4, steps_done: 0, brand: {}, problems: {}, labels: {}, steps: STEPS.map((key) => ({ key, title: key, hint: "", live: false, state: key === at ? "current" : "next", link: null })) });
const VIEW: PrepareView = {
  server: { id: "s1", label: "box-1", status: "planned", address: "198.51.100.7", ssh_host_key_fingerprint: "", host_hold_until: null, client: { id: "c1", name: "Example Co", slug: "example-co" }, archived: false },
  provisioning_key: { public_key: "ssh-ed25519 AAAAexample cp-bootstrap-box-1", fingerprint: "SHA256:k", expires_at: null }, edtech_ops_key: { fingerprint: "SHA256:o" }, from_configured: true, blockers: [],
  releases: [{ id: "r1", tag: "v1.4.0" }], refused_releases: [], host_commands: { provisioning_key: "make the setup key", edtech_ops_key: "make the deploy key" }, prepare: null,
};
const run = (over: Partial<PrepareRun>): PrepareRun => ({
  id: "p1", state: "requested", failure_code: "", release: { id: "r1", tag: "v1.4.0" }, presented_fingerprint: PIN, confirmed_fingerprint: "", created_at: "2026-12-27T09:00:00Z", confirmed_at: null, started_at: null, finished_at: null, deadline: null, exit_status: null, lost: false,
  result: { status: "", exit_code: null, changed: null, floor: "", release_key: "", reason: "" }, log: "", baseline: null, baseline_exit_status: null, baseline_log: "", stages: [], root_line_removed: false, app_dir: "/opt/edtech/example-co", version: 1, ...over,
});

function open(at: "server_confirm" | "prepare", first: PrepareView, me = OWNER, refuse?: Response) {
  const state = { view: first, sent: [] as [string, unknown][], checks: 0 };
  renderApp("/onboarding/o1", me, async (request, url) => {
    if (request.method === "GET") {
      if (url.pathname === "/api/onboarding/o1/") return Response.json(setup(at));
      if (url.pathname === "/api/onboarding/o1/checks/") { state.checks += 1; return Response.json({ results: [] }); }
      if (url.pathname === "/api/servers/") return Response.json(page([{ id: "s1", label: "box-1", address: "198.51.100.7", status: "planned", archived_at: null, client: "c1" }]));
      if (url.pathname === "/api/servers/s1/prepare/") return Response.json(state.view);
      return undefined;
    }
    if (!url.pathname.includes("/prepare/")) return Response.json(setup(at));
    state.sent.push([url.pathname.replace("/api/servers/s1/prepare/", ""), await request.json()]);
    return refuse?.clone() ?? Response.json(state.view);
  });
  return state;
}

describe("the wizard's server steps", () => {
  it("reads the fingerprint only once the server's name is typed", async () => {
    const user = userEvent.setup();
    const state = open("server_confirm", VIEW);
    const form = within(await screen.findByRole("form", { name: "Read the fingerprint" }));
    expect(form.getByText(VIEW.provisioning_key!.public_key)).toBeVisible();
    const go = form.getByRole("button", { name: "Read the fingerprint" });
    await user.type(form.getByRole("textbox"), "box-2");
    expect(go).toBeDisabled();
    await user.clear(form.getByRole("textbox"));
    await user.type(form.getByRole("textbox"), "box-1");
    await user.click(go);
    await waitFor(() => expect(state.sent).toEqual([["", { release: "r1", confirm: "box-1" }]]));
  });

  it("says what is missing and does not start without it", async () => {
    open("server_confirm", { ...VIEW, provisioning_key: null, edtech_ops_key: null, releases: [], blockers: ["no_access_key", "no_usable_release", "no_provisioning_key", "no_edtech_ops_key"] });
    const form = within(await screen.findByRole("form", { name: "Read the fingerprint" }));
    expect(form.getByText("make the setup key")).toBeVisible();
    expect(form.getByText("make the deploy key")).toBeVisible();
    expect(form.getByRole("list", { name: "Still needed" })).toHaveTextContent(/^Add at least one person's SSH key to Server access first\.No release can prepare a server yet\.$/);
    expect(form.getByRole("button", { name: "Read the fingerprint" })).toBeDisabled();
  });

  it("makes the missing keys by a button, follows them, and then shows the line to add", async () => {
    const user = userEvent.setup();
    const state = open("server_confirm", { ...VIEW, provisioning_key: null, edtech_ops_key: null, blockers: ["no_provisioning_key", "no_edtech_ops_key"], keys_request: null });
    const button = await screen.findByRole("button", { name: "Make the keys" });
    expect(screen.queryByText("make the setup key")).toBeNull(); // no command to type
    const asked = { failure_code: "", requested_at: "2026-12-28T09:00:00Z", finished_at: null };
    state.view = { ...state.view, keys_request: { ...asked, state: "requested" } };
    await user.click(button);
    expect(await screen.findByText("Making the server's keys…")).toBeVisible();
    expect(state.sent).toEqual([["keys/", {}]]);
    state.view = { ...VIEW, keys_request: { ...asked, state: "ok" } };
    expect(await screen.findByText(VIEW.provisioning_key!.public_key, undefined, { timeout: 5_000 })).toBeVisible();
    // replacing a working line is asked first: what stops, and how to get back in
    const sent = state.sent.length;
    await user.click(screen.getByRole("button", { name: "Make a new line" }));
    expect(screen.getByText(/^The line above stops working as soon as the new one is made\./)).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Keep this line" }));
    expect(state.sent).toHaveLength(sent);
    await user.click(screen.getByRole("button", { name: "Make a new line" }));
    await user.click(screen.getByRole("button", { name: "Replace it" }));
    await waitFor(() => expect(state.sent.at(-1)).toEqual(["keys/", { new_provisioning_key: true }]));
  }, 15_000);

  it("says why the keys were not made, and offers the button again", async () => {
    open("server_confirm", { ...VIEW, blockers: ["provisioning_key_expired"], keys_request: { state: "failed", failure_code: "timeout", requested_at: "2026-12-28T09:00:00Z", finished_at: null } });
    expect(await screen.findByText("The panel did not make the keys in time. Try again.")).toBeVisible();
    expect(screen.getByText("The setup line has expired. Make a new one.")).toBeVisible();
    expect(screen.queryByText(VIEW.provisioning_key!.public_key)).toBeNull();
    expect(screen.getByRole("button", { name: "Make the keys" })).toBeEnabled();
  });

  it("confirms exactly the fingerprint on screen, once compared, and says a refusal in words", async () => {
    const user = userEvent.setup();
    const state = open("server_confirm", { ...VIEW, prepare: run({ state: "host_key_shown" }) }, OWNER, apiError(409, "fingerprint_mismatch"));
    const form = within(await screen.findByRole("form", { name: "Confirm the fingerprint" }));
    expect(form.getByText(PIN)).toBeVisible();
    const confirm = form.getByRole("button", { name: "Confirm the fingerprint" });
    expect(confirm).toBeDisabled();
    await user.click(form.getByRole("checkbox"));
    await user.click(confirm);
    await waitFor(() => expect(state.sent).toEqual([["p1/confirm-host-key/", { fingerprint: PIN }]]));
    expect(await form.findByRole("alert")).toHaveTextContent("The fingerprint changed while you were looking at it. Read it again.");
  });

  it("says it when the server moved to another client before the run", async () => {
    const user = userEvent.setup();
    open("prepare", { ...VIEW, prepare: run({ state: "confirmed", confirmed_fingerprint: PIN }) }, OWNER, apiError(409, "client_changed"));
    const form = within(await screen.findByRole("form", { name: "Prepare the server" }));
    await user.type(form.getByRole("textbox"), "box-1");
    await user.click(form.getByRole("button", { name: "Start preparing" }));
    expect(await form.findByRole("alert")).toHaveTextContent("The server now belongs to another client. Stop this, then start a new prepare.");
    expect(form.getByRole("button", { name: "Stop this" })).toBeEnabled();
  });

  it("Prepare sends the person to the fingerprint first, and waits for the hour", async () => {
    const user = userEvent.setup();
    const state = open("prepare", VIEW);
    expect(await screen.findByText("The fingerprint comes first.")).toBeVisible();
    state.view = { ...VIEW, server: { ...VIEW.server, host_hold_until: "2030-01-07T13:55:00Z" }, prepare: run({ state: "confirmed", confirmed_fingerprint: PIN }) };
    await user.click(screen.getByRole("button", { name: "Confirm the server" }));
    await user.click(await screen.findByRole("button", { name: "Go to Prepare" }));
    const form = within(await screen.findByRole("form", { name: "Prepare the server" }));
    expect(form.getByText("The one-hour wait is running. Prepare can start at 7 Jan 2030, 15:55.")).toBeVisible();
    for (const last of [PIN, "v1.4.0", "/opt/edtech/example-co"]) expect(form.getByText(last)).toBeVisible(); // seen before anything runs as root
    await user.type(form.getByRole("textbox"), "box-1");
    expect(form.getByRole("button", { name: "Start preparing" })).toBeDisabled();
    expect(state.sent).toEqual([]);
  });

  it("follows the stages, and ends prepared", async () => {
    open("prepare", { ...VIEW, prepare: run({ state: "baseline" }) });
    const stages = within(await screen.findByRole("list", { name: "Stages" }));
    expect(stages.getAllByRole("listitem").map((row) => row.lastChild!.textContent)).toEqual(["done", "running now", ...Array<string>(6).fill("not started")]);
  });

  const stage = (name: PrepareStage["name"], over: Partial<PrepareStage> = {}): PrepareStage => ({ name, started_at: "2026-12-30T09:00:00Z", finished_at: null, exit_status: null, lost: false, summary: null, log: "", ...over });

  it.each([["app", 3], ["env", 4], ["sites", 5], ["harden", 6]] as const)("says that the %s stage is the one running", async (state, at) => {
    open("prepare", { ...VIEW, prepare: run({ state, stages: [stage(state)] }) });
    const rows = within(await screen.findByRole("list", { name: "Stages" })).getAllByRole("listitem");
    expect(rows).toHaveLength(8);
    expect(rows.findIndex((row) => row.getAttribute("aria-current") === "step")).toBe(at);
  });

  it.each(["baseline", "ok"] as const)("an older release never shows the later stages (%s)", async (state) => {
    open("prepare", { ...VIEW, prepare: run({ state, root_line_removed: true, steps_after_setup: false }) });
    expect(within(await screen.findByRole("list", { name: "Stages" })).getAllByRole("listitem")).toHaveLength(4);
  });

  it("a later stage that failed shows the server's reason in the open, and its log on demand", async () => {
    const reason = "api.example.test has no A record";
    open("prepare", { ...VIEW, prepare: run({ state: "failed", failure_code: "sites_dns_not_ready", stages: [stage("app", { log: "app log" }), stage("sites", { log: "sites log", summary: { status: "failed", exit_code: 3, changed: 0, reason } })] }) });
    expect(await screen.findByRole("alert")).toHaveTextContent("Fix the names listed below");
    expect(screen.getByText(reason)).toBeVisible();
    expect(screen.getByText("sites log")).not.toBeVisible();
  });

  it("a domain that is not pointed yet is a calm 'not yet', with what to fix in view", async () => {
    const stages: PrepareRun["stages"] = [{ name: "sites", started_at: "2026-12-27T10:00:00Z", finished_at: "2026-12-27T10:01:00Z", exit_status: 3, lost: false, summary: { status: "failed", exit_code: 3, changed: 0, reason: "www has no A record" }, log: "" }];
    open("prepare", { ...VIEW, prepare: run({ state: "failed", failure_code: "sites_dns_not_ready", stages }) });
    expect(await screen.findByRole("alert")).toHaveTextContent("Not ready yet: run it again later.");
    expect(screen.getByText("www has no A record")).toBeVisible();
    expect(screen.getByRole("button", { name: "Start again" })).toBeVisible();
  });

  it("an older release goes from the setup straight to the end", async () => {
    open("prepare", { ...VIEW, prepare: run({ state: "closing" }) });
    const stages = within(await screen.findByRole("list", { name: "Stages" }));
    expect(stages.getAllByRole("listitem").map((row) => row.lastChild!.textContent)).toEqual(["done", "done", "done", "running now"]);
  });

  it("asks for the step's line again as soon as the prepare moves on", async () => {
    const user = userEvent.setup();
    const state = open("server_confirm", { ...VIEW, prepare: run({ state: "host_key_shown" }) });
    const form = within(await screen.findByRole("form", { name: "Confirm the fingerprint" }));
    await waitFor(() => expect(state.checks).toBeGreaterThan(0));
    const before = state.checks;
    state.view = { ...VIEW, prepare: run({ state: "confirmed", confirmed_fingerprint: PIN }) };
    await user.click(form.getByRole("checkbox"));
    await user.click(form.getByRole("button", { name: "Confirm the fingerprint" }));
    expect(await screen.findByRole("button", { name: "Go to Prepare" })).toBeVisible();
    await waitFor(() => expect(state.checks).toBeGreaterThan(before));
  });

  it("a failure says why, keeps the server's own words closed, and starts again from the fingerprint", async () => {
    const user = userEvent.setup();
    open("prepare", { ...VIEW, prepare: run({ state: "failed", failure_code: "setup_failed", log: "line of the log" }) });
    expect(await screen.findByRole("alert")).toHaveTextContent("The setup reported a failure.");
    expect(screen.getByText("line of the log")).not.toBeVisible();
    await user.click(screen.getByRole("button", { name: "Start again" }));
    expect(await screen.findByRole("heading", { name: "Confirm this is your server", level: 2 })).toBeVisible();
    expect(await screen.findByRole("form", { name: "Read the fingerprint" })).toBeVisible(); // at once, under the reason
    expect(screen.getByRole("alert")).toHaveTextContent("The setup reported a failure.");
  });

  it("a key the server still accepts is said in red and removed by its own request", async () => {
    const user = userEvent.setup();
    const state = open("prepare", { ...VIEW, prepare: run({ state: "key_left" }) });
    const form = within(await screen.findByRole("form", { name: "Remove the setup key" }));
    await user.type(form.getByRole("textbox"), "box-1");
    await user.click(form.getByRole("button", { name: "Remove the setup key" }));
    await waitFor(() => expect(state.sent).toEqual([["p1/remove-key/", { confirm: "box-1" }]]));
  });

  it("asks nothing for someone who is not an Owner, nor for an Owner still limited after a recovery", async () => {
    open("server_confirm", VIEW, { ...OWNER, dangerous_suspended_until: new Date(Date.now() + 3_600_000).toISOString() });
    expect(await screen.findByText("Only an Owner can do this step.")).toBeVisible();
    expect(screen.queryByRole("form")).toBeNull();
  });
});

it("every failure and refusal has its Arabic", () => {
  expect([...Object.values(PREPARE_FAILURE_TEXT), prepareFailureText("no_such_code"), ...ALL_REFUSALS()].filter((text) => !Object.hasOwn(BOARD_AR, text))).toEqual([]);
});
