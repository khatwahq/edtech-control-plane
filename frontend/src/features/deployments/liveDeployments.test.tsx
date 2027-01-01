import { act, cleanup, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import type { Me } from "@/lib/api/api";
import type { ClientDetail, Server } from "@/features/fleet/fleetApi";
import { BOARD_AR } from "@/i18n/designBoards";
import { LIVE_DEPLOY_AR } from "@/i18n/designBoardsLiveDeploy";
import { apiError, meWith, page, requestsOf } from "@/test/api";
import { openClientHub } from "@/test/clientHub";
import { readSources } from "@/test/files";
import { renderApp, renderPart } from "@/test/renderApp";

import { describeCodeIn, REFUSAL_TEXT } from "./codes";
import type { Deployment } from "./deploymentsApi";
import { ENDED_ASK_AGAIN, LIVE_ERROR_SENTENCES, raisedAlert } from "./logic";
import { DeploymentStateBadge } from "./parts";

const NOW = Date.parse("2026-12-31T10:00:00Z");
const DIGEST = "ab".repeat(32);
const PLAIN = /[\u2066-\u2069]/g;

/** A live client's deployment as DeploymentSerializer answers it (backend tests/deployments/test_live.py). */
function live(fields: Partial<Deployment> = {}): Deployment {
  return {
    id: "d1", job: "j1", client: "c1", client_name: "Client A", client_slug: "client-a", server: "s1",
    server_label: "server-one", release: "r2", tag: "v1.2.0", kind: "update", reconciles: null, stage: "live",
    state: "awaiting_confirmation", requested_by: "op@example.test", requested_by_name: "Op", reason: "monthly update",
    approval_rule: "", from_version: "v1.0.0", expected_version: "", dry_run_at: "2026-12-31T09:55:00Z", dry_run_result: "dry_run_ok",
    confirm_until: "2026-12-31T10:25:00Z", confirmed_at: null, exit_status: null, lost: false, result: "",
    running_version: "", refusal: "", started_at: null, finished_at: null, verify_until: null, settled_at: null,
    pull_access_revoked: null, backup_unverified_no_agent: false, first_gated_file: null, created_at: "2026-12-31T09:54:00Z",
    approved_by: null, approved_at: null, dry_run_digest: DIGEST, server_verified: true, steps: [],
    ...fields,
  };
}
const waiting = (fields: Partial<Deployment> = {}) => live({ state: "approved", approval_rule: "second_person", ...fields });

const OWNER = { roles: [{ id: "r0", name: "Owner", is_system: true }] };
const DEPLOYER = meWith("clients.view", "servers.view", "deploy.live");
const OWNER_ME: Me = { ...meWith("clients.view", "servers.view", "deploy.live", "deploy.approve"), ...OWNER };
/** Holds deploy.approve and a client reader only, as the backend's test does. */
const APPROVER: Me = { ...meWith("clients.view", "deploy.approve"), email: "second@example.test" };

/** The server: one deployment, a fresh code before each of `purposes`, and `answer` for each write. */
function open(me: Me, first: Deployment, writes: Record<string, (body: Record<string, unknown>) => Response | Deployment> = {}, purpose = "") {
  let row = first;
  let proven = !purpose;
  const sent: [string, unknown][] = [];
  const view = renderApp("/deployments/d1", me, async (request, url) => {
    if (url.pathname === "/api/auth/step-up/") {
      sent.push(["step-up", ((await request.json()) as { purpose: string }).purpose]);
      proven = true;
      return new Response(null, { status: 204 });
    }
    if (url.pathname === "/api/deployments/d1/" && request.method === "GET") return Response.json(row);
    const name = /^\/api\/deployments\/d1\/(\w+)\/$/.exec(url.pathname)?.[1];
    if (!name || !writes[name]) return undefined;
    const body = (await request.json()) as Record<string, unknown>;
    const answer = writes[name](body);
    sent.push([name, body]);
    if (answer instanceof Response) return answer; // the refusals come before the fresh code, as in the backend
    if (!proven) return apiError(403, "step_up_required", { purpose });
    row = answer;
    return Response.json(row);
  });
  return { ...view, sent };
}

const start = () => {
  vi.useFakeTimers({ shouldAdvanceTime: true, now: NOW });
  return userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
};
async function code(user: ReturnType<typeof userEvent.setup>, says: string) {
  const dialog = await screen.findByRole("dialog", { name: "Confirm it is you" });
  expect(dialog).toHaveTextContent(says);
  await user.type(within(dialog).getByLabelText("Authenticator code"), "123456");
  await user.click(within(dialog).getByRole("button", { name: "Confirm" }));
}
const NEEDS_REASON = () => Response.json({ status: 400, code: "invalid", message: "Invalid.", fields: { reason: ["Nobody else can approve this. Give a reason to deploy alone."] } }, { status: 400 });
const slug = () => screen.findByRole("textbox", { name: "Type client-a to confirm" });
const confirmAs = (rule: string) => () => live({ state: "approved", approval_rule: rule });

afterEach(() => vi.useRealTimers());

describe("Deploy on a live client", () => {
  const CLIENT = {
    id: "c1", name: "Client A", slug: "client-a", kind: "customer", stage: "live", status: "active", support_policy: "stop",
    support_until: null, contract_start: null, contract_end: null, notes: "", domain: "", version: 1,
    pinned_release: null, pinned_release_tag: null, pin_attention: null,
    update_eligibility: { allowed: true, reason: "support_active" }, went_live_at: "2026-12-24T10:05:00Z",
    created_at: "2026-01-01T00:00:00Z", updated_at: "2026-01-01T00:00:00Z", contacts: [],
  } as ClientDetail;
  const SERVER = { id: "s1", label: "server-one", status: "ready", client: "c1", client_name: "Client A", installed_release_tag: "v1.0.0", archived_at: null } as Server;
  const dialogFor = async (client: ClientDetail, releases = [{ id: "r2", tag: "v1.2.0", published_at: null }]) => {
    const user = userEvent.setup();
    const { fetch } = renderApp("/clients", DEPLOYER, (request, url) => {
      if (request.method !== "GET") return undefined;
      if (url.pathname === "/api/clients/") return Response.json(page([client]));
      if (url.pathname === "/api/clients/c1/") return Response.json(client);
      if (url.pathname === "/api/clients/c1/deployments/") return Response.json({ results: [], eligible_releases: releases, server_warnings: {} });
      if (url.pathname === "/api/servers/") return Response.json(page([SERVER]));
      return undefined;
    });
    const hub = await openClientHub(user, "Platform");
    await user.click(await hub.findByRole("button", { name: "Deploy" }));
    return { fetch, dialog: within(await screen.findByRole("dialog", { name: "Deploy to Client A" })) };
  };

  it("one that went live gets the form, and is told that it is live and who approves", async () => {
    const { dialog } = await dialogFor(CLIENT);
    expect(dialog.getByRole("note")).toHaveTextContent("This is a live site. After the dry-run a second person approves it, or an Owner writes why they deploy alone.");
    expect(dialog.getByRole("combobox", { name: "Release" })).toBeVisible();
    expect(await dialog.findByRole("checkbox", { name: /server-one/ })).toBeVisible();
    expect(dialog.getByRole("button", { name: "Request deployment" })).toBeVisible();
  });

  it("one with no go-live record stays closed", async () => {
    const { dialog } = await dialogFor({ ...CLIENT, went_live_at: null });
    expect(dialog.getByRole("note")).toHaveTextContent(/The live gate is closed.*no go-live record/);
    expect(dialog.queryByRole("button", { name: "Request deployment" })).toBeNull();
  });

  it("a suspended one says only that", async () => {
    const { dialog } = await dialogFor({ ...CLIENT, status: "suspended", update_eligibility: { allowed: false, reason: "client_suspended" } });
    expect(dialog.getByRole("note")).toHaveTextContent("The client is suspended: no updates.");
  });

  it("with no release for it, says that it also needs a signed one", async () => {
    const { dialog } = await dialogFor(CLIENT, []);
    expect(dialog.getByText(/No release can go to this client now/)).toHaveTextContent("A live client also needs a release whose signature the panel checked.");
  });

  it.each([
    ["one that went live", CLIENT.went_live_at, true],
    ["one with no go-live record", null, false],
  ])("the Deployments page's own window opens the same door: %s", async (_name, wentLive, opens) => {
    const user = userEvent.setup();
    const client = { ...CLIENT, went_live_at: wentLive };
    renderApp("/deployments", DEPLOYER, (_request, url) => {
      if (url.pathname === "/api/deployments/") return Response.json({ ...page([]), summary: { failed_30_days: 0 } });
      if (url.pathname === "/api/clients/") return Response.json(page([client]));
      if (url.pathname === "/api/clients/c1/") return Response.json(client);
      if (url.pathname === "/api/clients/c1/deployments/") return Response.json({ results: [], eligible_releases: [{ id: "r2", tag: "v1.2.0", published_at: null }], server_warnings: {} });
      if (url.pathname === "/api/servers/") return Response.json(page([SERVER]));
      return undefined;
    });
    // off while the page loads; the empty list then brings a second one
    const button = () => screen.getAllByRole("button", { name: "New deployment" })[0]!;
    await waitFor(() => expect(button()).toBeEnabled());
    await user.click(button());
    const dialog = within(await screen.findByRole("dialog", { name: "New deployment" }));
    await user.click(dialog.getByRole("combobox", { name: "Client" }));
    await user.click(await screen.findByRole("option", { name: "Client A" }));
    expect(await dialog.findByText(opens ? "This is a live site." : "The live gate is closed.")).toBeVisible();
    expect(dialog.queryAllByRole("button", { name: "Request deployment" })).toHaveLength(opens ? 1 : 0);
  });
});

describe("Confirming a live deployment", () => {
  it("someone who is not an Owner can only wait for the second person, and sends no reason", async () => {
    const user = start();
    const { sent } = open(DEPLOYER, live(), { confirm: confirmAs("second_person") }, "deploy.confirm");
    await user.type(await slug(), "client-a");
    expect(screen.queryByRole("radio")).toBeNull();
    expect(screen.queryByLabelText(/Why without/)).toBeNull();
    expect(screen.getByText(/Only an Owner may deploy to a live client alone/)).toBeVisible();
    expect(screen.getByText(/Until 12:25, Cairo time/)).toBeVisible(); // the end counts from the dry-run
    await user.click(screen.getByRole("button", { name: "Confirm and wait for approval" }));
    await code(user, "Confirm a deployment after its dry-run");
    expect(await screen.findByText("Confirmed. It waits for a second person.")).toBeVisible();
    expect(sent.at(-1)).toEqual(["confirm", { confirm: "client-a" }]);
  });

  it("an Owner whom somebody else could approve waits unless they choose otherwise", async () => {
    const user = start();
    const { sent } = open(OWNER_ME, live(), { confirm: confirmAs("second_person") }, "deploy.confirm");
    await user.type(await slug(), "client-a");
    expect(screen.getByRole("radio", { name: "Wait for a second person" })).toBeChecked();
    expect(screen.getByRole("radio", { name: "Deploy alone, as an Owner" })).not.toBeChecked();
    await user.click(screen.getByRole("button", { name: "Confirm and wait for approval" }));
    await code(user, "Confirm a deployment after its dry-run");
    await screen.findByText("Confirmed. It waits for a second person.");
    expect(sent.at(-1)).toEqual(["confirm", { confirm: "client-a" }]);
  });

  it("an Owner goes without that person only with a written reason (owner_bypass), then starts the run", async () => {
    const user = start();
    const { sent } = open(OWNER_ME, live(), { confirm: confirmAs("owner_bypass"), run: () => live({ state: "queued", approval_rule: "owner_bypass" }) }, "deploy.confirm");
    await user.type(await slug(), "client-a");
    await user.click(screen.getByRole("radio", { name: "Deploy alone, as an Owner" }));
    const button = screen.getByRole("button", { name: "Confirm without a second person" });
    expect(button).toBeDisabled();
    await user.type(screen.getByLabelText(/Why without a second person/), "   ");
    expect(button).toBeDisabled();
    await user.type(screen.getByLabelText(/Why without a second person/), "The approver is away ");
    await user.click(button);
    await code(user, "Confirm a deployment after its dry-run");
    await user.click(await screen.findByRole("button", { name: "Start the run" }));
    await waitFor(() => expect(sent.at(-1)).toEqual(["run", {}]));
    expect(sent.filter(([name]) => name === "confirm").at(-1)).toEqual(["confirm", { confirm: "client-a", reason: "The approver is away" }]);
  });

  it("back to waiting: a reason already written is not sent", async () => {
    const user = start();
    const { sent } = open(OWNER_ME, live(), { confirm: confirmAs("second_person") });
    await user.type(await slug(), "client-a");
    await user.click(screen.getByRole("radio", { name: "Deploy alone, as an Owner" }));
    await user.type(screen.getByLabelText(/Why without a second person/), "in a hurry");
    await user.click(screen.getByRole("radio", { name: "Wait for a second person" }));
    await user.click(screen.getByRole("button", { name: "Confirm and wait for approval" }));
    await waitFor(() => expect(sent).toEqual([["confirm", { confirm: "client-a" }]]));
  });

  it("an Owner whom nobody else can approve is asked for the reason before any code (single_holder)", async () => {
    const user = start();
    const { sent } = open(OWNER_ME, live(), { confirm: (body) => (body.reason ? confirmAs("single_holder")() : NEEDS_REASON()) }, "deploy.confirm");
    await user.type(await slug(), "client-a");
    await user.click(screen.getByRole("button", { name: "Confirm and wait for approval" }));
    expect(await screen.findByText("Nobody else can approve this now, so it can only go without a second person. Write why.")).toBeVisible();
    expect(screen.queryByRole("alert")).toBeNull(); // the next step, not a fault
    expect(screen.queryByRole("radio")).toBeNull();
    expect(sent).toEqual([["confirm", { confirm: "client-a" }]]); // no fresh code was spent
    expect(await slug()).toHaveValue("client-a");
    await user.type(screen.getByLabelText(/Why without a second person/), "urgent fix");
    await user.click(screen.getByRole("button", { name: "Confirm without a second person" }));
    await code(user, "Confirm a deployment after its dry-run");
    expect(await screen.findByRole("button", { name: "Start the run" })).toBeVisible();
    expect(sent.at(-1)).toEqual(["confirm", { confirm: "client-a", reason: "urgent fix" }]);
  });

  it.each([
    ["approver_required", 409, "Nobody else can approve this now, and only an Owner may deploy to a live client alone. Ask an Owner to request it."],
    ["owner_required", 403, "Only an Owner may deploy to a live client without a second person."],
    ["server_release_unverified", 409, REFUSAL_TEXT.server_release_unverified!],
    ["live_gate_closed", 409, REFUSAL_TEXT.live_gate_closed!],
    ["expired", 409, REFUSAL_TEXT.expired!],
  ])("a refusal %s reads in plain words, and the form stays", async (refusal, status, text) => {
    const user = start();
    open(DEPLOYER, live(), { confirm: () => apiError(status, refusal) });
    await user.type(await slug(), "client-a");
    await user.click(screen.getByRole("button", { name: "Confirm and wait for approval" }));
    expect(await screen.findByText(text)).toBeVisible();
    expect(await slug()).toHaveValue("client-a");
  });

  it("a server that did not check the signed release is said before anything else", async () => {
    start();
    open(OWNER_ME, live({ server_verified: false }));
    expect(await screen.findByText(REFUSAL_TEXT.server_release_unverified!)).toBeVisible();
    expect(screen.queryByRole("textbox", { name: /to confirm/ })).toBeNull();
    expect(screen.queryByRole("radio")).toBeNull();
  });

  it("only the requester may confirm, and a reconcile needs no approval: the plain form", async () => {
    start();
    open(OWNER_ME, live({ requested_by: "someone@example.test" }));
    expect(await screen.findByText("Only Op, who asked for it, can confirm it.")).toBeVisible();
    cleanup();
    open(OWNER_ME, live({ kind: "reconcile", reconciles: "d0" }));
    expect(await screen.findByRole("button", { name: "Confirm deployment" })).toBeVisible();
    expect(screen.queryByRole("radio")).toBeNull();
  });

  it("after the 30 minutes nothing can be confirmed", async () => {
    start();
    open(OWNER_ME, live({ confirm_until: "2026-12-31T09:59:00Z" }));
    expect(await screen.findByText(/The 30 minutes after the dry-run have passed/)).toBeVisible();
    expect(await slug()).toBeDisabled();
  });
});

describe("The second person", () => {
  it.each([
    ["waits for the second person", waiting(), "Waiting for approval"],
    ["is approved", waiting({ approved_by: "second@example.test" }), "Confirmed"],
    ["needs nobody else", live({ state: "approved", approval_rule: "single_holder" }), "Confirmed"],
  ])("the badge of a deployment that %s", async (_name, row, says) => {
    renderPart(<DeploymentStateBadge row={row} />, DEPLOYER);
    expect(await screen.findByText(says)).toBeVisible();
  });

  it("opens the list of deployments with deploy.approve and a client reader only, and is offered no deploy", async () => {
    renderApp("/deployments", APPROVER, (_request, url) => (url.pathname === "/api/deployments/" ? Response.json({ ...page([waiting()]), summary: { failed_30_days: 0 } }) : undefined));
    const table = within(await screen.findByRole("table", { name: "Deployment history" }));
    expect(table.getByText("server-one")).toBeVisible();
    expect(table.getAllByText("Waiting for approval")[0]).toBeInTheDocument();
    expect(table.queryByText("Confirmed")).toBeNull();
    cleanup();
    renderApp("/deployments", { ...APPROVER, language: "ar" }, (_request, url) => (url.pathname === "/api/deployments/" ? Response.json({ ...page([waiting()]), summary: { failed_30_days: 0 } }) : undefined));
    expect((await screen.findAllByText("مستني الموافقة"))[0]).toBeInTheDocument();
    expect(screen.queryByText("متأكّد")).toBeNull();
    expect(screen.queryByRole("button", { name: "New deployment" })).toBeNull();
  });

  it("opens the page with deploy.approve alone, sees who, what and where, and approves the plan they saw with a fresh code", async () => {
    const user = start();
    const { sent } = open(APPROVER, waiting(), { approve: () => waiting({ approved_by: "second@example.test", approved_at: "2026-12-31T10:01:00Z" }) }, "deploy.approve");
    const facts = await screen.findByLabelText("What you approve");
    for (const text of ["Op (op@example.test)", "Client A (client-a)"]) expect(within(facts).getByText(text)).toHaveClass("font-sans"); // a bare <bdi> reads as code
    for (const text of ["v1.0.0", "v1.2.0", "server-one", "monthly update"]) expect(within(facts).getByText(text)).toBeVisible();
    expect(screen.getByRole("region", { name: "Dry-run" })).toHaveTextContent("The dry-run passed"); // the plan they approve is open for them
    expect(screen.getByText(/must stay signed in too, until the run starts/)).toBeVisible();
    const button = screen.getByRole("button", { name: "Approve this deployment" });
    await user.type(screen.getByRole("textbox", { name: "Type client-a to approve" }), "client-");
    expect(button).toBeDisabled();
    await user.type(screen.getByRole("textbox", { name: "Type client-a to approve" }), "a");
    await user.click(button);
    await code(user, "Approve another person's deployment to a live client");
    expect(await screen.findByText("Confirmed. Only Op, who asked for it, can start the run.")).toBeVisible();
    expect(sent.filter(([name]) => name === "step-up")).toEqual([["step-up", "deploy.approve"]]);
    expect(sent.at(-1)).toEqual(["approve", { confirm: "client-a", dry_run_digest: DIGEST }]);
  });

  it.each([
    ["approver_not_eligible", 403, /one of you invited the other.*in the last 30 days/],
    ["permission_denied", 403, /You do not hold the permission to approve live deployments/],
    ["self_approval", 403, /Another person must approve it/],
    ["dry_run_mismatch", 409, /is not this deployment's dry-run/],
    ["wrong_state", 409, /no longer at that step/],
  ])("a refusal %s reads in plain words", async (refusal, status, text) => {
    const user = start();
    open(APPROVER, waiting(), { approve: () => apiError(status, refusal) });
    await user.type(await screen.findByRole("textbox", { name: "Type client-a to approve" }), "client-a");
    await user.click(screen.getByRole("button", { name: "Approve this deployment" }));
    expect(await screen.findByText(text)).toBeVisible();
  });

  it("the requester never approves, even with the permission: they see for whom it waits, and no run", async () => {
    start();
    open(OWNER_ME, waiting());
    expect(await screen.findByText("Confirmed. It waits for a second person.")).toBeVisible();
    expect(screen.getByText(/Anybody else who may approve live deployments can do it/)).toBeVisible();
    expect(screen.getByText(/send them the link of this page/)).toBeVisible();
    expect(screen.getByText("To deploy alone instead, cancel this one and request it again.")).toBeVisible();
    expect(screen.queryByRole("button", { name: "Approve this deployment" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Start the run" })).toBeNull();
  });

  it("a requester who is not an Owner is not offered to go alone, and a reader without the permission is told so", async () => {
    start();
    open(DEPLOYER, waiting());
    await screen.findByText("Confirmed. It waits for a second person.");
    expect(screen.queryByText(/To deploy alone instead/)).toBeNull();
    cleanup();
    open(DEPLOYER, waiting({ requested_by: "someone@example.test" }));
    expect(await screen.findByText("You do not hold the permission to approve live deployments. After the approval, someone@example.test starts the run.")).toBeVisible();
    expect(screen.queryByRole("button", { name: "Approve this deployment" })).toBeNull();
  });
});

describe("The run of a live deployment", () => {
  it("after the approval the requester starts it, and sees who approved", async () => {
    const user = start();
    const { sent } = open(DEPLOYER, waiting({ approved_by: "second@example.test" }), { run: () => waiting({ state: "queued", approved_by: "second@example.test" }) });
    expect(await screen.findByText("Approved by second@example.test.")).toBeVisible();
    expect(screen.getByText(/This is a live site\./)).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Start the run" }));
    expect(await screen.findByRole("heading", { level: 2, name: "Deploying v1.2.0 to Client A" })).toBeVisible();
    expect(screen.getByText("Queued")).toBeVisible();
    expect(sent).toEqual([["run", {}]]);
  });

  it.each([
    ["approver_not_eligible", waiting({ approved_by: "second@example.test" }), /The approval no longer counts/],
    ["approver_required", live({ state: "approved", approval_rule: "single_holder" }), /Somebody else can approve now/],
    ["approver_required", live({ state: "approved", approval_rule: "owner_bypass" }), /You are no longer an Owner/],
  ])("an approval that stopped counting (%s) says to ask again, not that something failed", async (refusal, row, text) => {
    const user = start();
    open(OWNER_ME, row, { run: () => apiError(409, refusal) });
    await user.click(await screen.findByRole("button", { name: "Start the run" }));
    const note = await screen.findByText(text);
    expect(note).toHaveTextContent("Cancel this one and request it again.");
    expect(screen.queryByRole("alert")).toBeNull();
    expect(within(note).getByRole("link", { name: "Open Client A's deployments" })).toHaveAttribute("href", "/clients/c1?tab=platform");
    expect(screen.getByRole("button", { name: "Cancel deployment" })).toBeVisible();
    expect(screen.queryByRole("button", { name: "Start the run" })).toBeNull(); // hidden, not grey: it can only be refused again
    expect(screen.queryByText("Confirmed. Nothing runs until you start it.")).toBeNull();
  });

  it("another refusal of the run keeps the button: it can be tried again", async () => {
    const user = start();
    const { sent } = open(OWNER_ME, waiting({ approved_by: "second@example.test" }), { run: () => apiError(409, "server_busy") });
    for (const times of [1, 2]) {
      await user.click(await screen.findByRole("button", { name: "Start the run" }));
      expect(await screen.findByRole("alert")).toBeVisible();
      expect(sent).toHaveLength(times);
    }
  });

  it("a double press sends one request, and none after it was accepted while the page still shows the old step", async () => {
    start();
    // the server's answer to a read stays "approved" for a moment after the 202
    const { sent } = open(OWNER_ME, waiting({ approved_by: "second@example.test" }), { run: () => waiting({ approved_by: "second@example.test" }) });
    const button = await screen.findByRole("button", { name: "Start the run" });
    const form = button.closest("form")!;
    act(() => { form.requestSubmit(); form.requestSubmit(); }); // both before React draws the first
    await waitFor(() => expect(sent).toHaveLength(1));
    await act(() => vi.advanceTimersByTimeAsync(200)); // accepted by now
    fireEvent.submit(form);
    await act(() => vi.advanceTimersByTimeAsync(200));
    expect(sent).toEqual([["run", {}]]);
    expect(screen.getByRole("button", { name: "Start the run" })).toBeDisabled();
  });

  it("the same found by the worker: nothing ran, ask again, and no alert is announced that was never raised", async () => {
    start();
    const ended = waiting({ state: "failed_nothing_changed", refusal: "approver_not_eligible", approved_by: "second@example.test", confirm_until: null });
    open(DEPLOYER, ended);
    expect(await screen.findByText(new RegExp(ENDED_ASK_AGAIN))).toBeVisible();
    expect(screen.queryByText(/alert was raised/i)).toBeNull();
    for (const refusal of ["approver_not_eligible", "approver_required", "approval_missing", "server_release_unverified", "release_not_signed"]) expect(raisedAlert({ ...ended, refusal })).toBeNull();
  });

  it("the later steps are UAT's: running, verifying, cancel before the run and reconcile after an unclear end", async () => {
    start();
    const run = { phase: "run" as const, seq: 0, step: "migrate", status: "ok", exit_status: 0, duration_ms: 1200 };
    open(DEPLOYER, live({ state: "running", started_at: "2026-12-31T10:00:00Z", confirm_until: null, steps: [run] }));
    await userEvent.setup({ advanceTimers: vi.advanceTimersByTime }).click(await screen.findByRole("button", { name: /^Technical details/ }));
    expect(within(await screen.findByRole("list", { name: "Run steps" })).getAllByRole("listitem")).toHaveLength(1);
    expect(screen.queryByText(/live gate/i)).toBeNull();
    cleanup();
    open(DEPLOYER, live({ state: "unknown", result: "lost", confirm_until: null }));
    expect(await screen.findByRole("button", { name: "Ask the server again" })).toBeVisible();
  });
});

describe("The live steps in Arabic", () => {
  const inArabic = (me: Me): Me => ({ ...me, language: "ar" });

  it("the Owner's two choices, the reason and the refusal", async () => {
    const user = start();
    open(inArabic(OWNER_ME), live(), { confirm: () => apiError(409, "server_release_unverified") });
    expect(await screen.findByRole("radio", { name: "استنى موافقة شخص تاني" })).toBeChecked();
    await user.click(screen.getByRole("radio", { name: "انشر لوحدك كمالك" }));
    await user.type(screen.getByLabelText(/ليه من غير شخص تاني/), "تصليح مستعجل");
    await user.type(screen.getByRole("textbox", { name: (name) => name.replace(PLAIN, "") === "اكتب client-a علشان تأكّد" }), "client-a");
    await user.click(screen.getByRole("button", { name: "أكّد من غير شخص تاني" }));
    expect(await screen.findByText(describeCodeIn("server_release_unverified", "ar"))).toBeVisible();
  });

  it("the approver's form and the word to keep the panel open", async () => {
    start();
    open(inArabic(APPROVER), waiting());
    expect(await screen.findByRole("button", { name: "وافق على النشر ده" })).toBeVisible();
    expect(screen.getByText(/خليك فاتح اللوحة لحد ما يبدأ/)).toBeVisible();
  });

  it("every sentence of these steps has its Arabic, and none is left over", () => {
    const source = readSources([".tsx", ".ts"]).filter(([path]) => /features\/deployments\/[^/]+$/.test(path) && !path.includes(".test.")).map(([, text]) => text).join("\n");
    const live = readSources([".tsx"]).filter(([path]) => /deployments\/(LiveApproval|DeploymentPage)\.tsx$/.test(path)).map(([, text]) => text).join("\n");
    const used = [...live.matchAll(/"((?:[^"\\]|\\.)*)"/g)].map((match) => match[1]!).filter((text) => /^[A-Z][a-z]+ .*|· section$/.test(text));
    expect(used.length).toBeGreaterThan(25);
    expect([...used, ...LIVE_ERROR_SENTENCES, ENDED_ASK_AGAIN].filter((text) => !Object.hasOwn(BOARD_AR, text))).toEqual([]);
    const known = new Set([...LIVE_ERROR_SENTENCES, ENDED_ASK_AGAIN, ...Object.values(REFUSAL_TEXT)]);
    expect(Object.keys(LIVE_DEPLOY_AR).filter((text) => !known.has(text) && !source.includes(`"${text}"`))).toEqual([]);
  });

  it("asks the API for nothing new to read the page", async () => {
    start();
    const { fetch } = open(APPROVER, waiting());
    await screen.findByLabelText("What you approve");
    expect(requestsOf(fetch).filter((line) => line.startsWith("POST"))).toEqual([]);
  });
});
