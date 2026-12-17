import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { apiError, chooseOption, meWith, optionsOf, page, requestsOf } from "@/test/api";
import { renderApp } from "@/test/renderApp";

import type { ClientDetail, Server } from "@/features/fleet/fleetApi";
import type { ClientDeployments, Deployment, DeploymentStep } from "./deploymentsApi";
import { POLL_MS, UNCLEAR_POLL_MS } from "./logic";

const NOW = Date.parse("2026-12-08T10:00:00Z");

const CLIENT: ClientDetail = {
  id: "c1", name: "Client A", slug: "client-a", kind: "internal", stage: "uat", status: "active", support_policy: "stop",
  support_until: null, contract_start: null, contract_end: null, notes: "", domain: "", version: 1,
  pinned_release: null, pinned_release_tag: null, pin_attention: null,
  update_eligibility: { allowed: true, reason: "support_active" },
  created_at: "2026-01-01T00:00:00Z", updated_at: "2026-01-01T00:00:00Z", contacts: [],
};
const LIVE: ClientDetail = { ...CLIENT, stage: "live" };

const SERVER = {
  id: "s1", label: "server-one", provider: "", region: "", address: "203.0.113.10", provider_ref: "", plan: "", os: "",
  vcpu: null, ram_mb: null, disk_gb: null, status: "ready", renewal_date: null, ssh_host_key_fingerprint: "SHA256:x",
  notes: "", client: "c1", client_name: "Client A", installed_release: "r0", installed_release_tag: "v1.0.0",
  installed_recorded_at: null, installed_attention: null, maintenance: null, archived_at: null, version: 1,
  created_at: "2026-01-01T00:00:00Z", updated_at: "2026-01-01T00:00:00Z",
} as Server;
const PLANNED = { ...SERVER, id: "s2", label: "server-planned", status: "planned" } as Server;

const step = (phase: DeploymentStep["phase"], seq: number, name: string, status = "ok", exit_status: number | null = 0): DeploymentStep =>
  ({ phase, seq, step: name, status, exit_status, duration_ms: 1200 });
const DRY_STEPS = [step("dry_run", 0, "preflight"), step("dry_run", 1, "images", "planned"), step("dry_run", 2, "switch", "planned")];

function deployment(fields: Partial<Deployment> = {}): Deployment {
  return {
    id: "d1", job: "j1", client: "c1", client_name: "Client A", client_slug: "client-a", server: "s1",
    server_label: "server-one", release: "r2", tag: "v1.2.0", kind: "update", reconciles: null, stage: "uat",
    state: "awaiting_confirmation", requested_by: "op@example.test", reason: "monthly update", approval_rule: "",
    from_version: "v1.0.0", expected_version: "", dry_run_at: "2026-12-08T09:55:00Z", dry_run_result: "dry_run_ok",
    confirm_until: "2026-12-08T10:25:00Z", confirmed_by: null, confirmed_at: null, exit_status: null, lost: false, result: "",
    running_version: "", refusal: "", started_at: null, finished_at: null, verify_until: null, settled_at: null,
    pull_access_revoked: null, backup_unverified_no_agent: false, first_gated_file: null, created_at: "2026-12-08T09:54:00Z",
    steps: DRY_STEPS,
    ...fields,
  };
}

const ELIGIBLE: ClientDeployments = {
  results: [],
  eligible_releases: [
    { id: "r2", tag: "v1.2.0", published_at: "2026-12-07T10:00:00Z" },
    { id: "r1", tag: "v1.1.0", published_at: null },
  ],
  server_warnings: {},
};

type Handler = (request: Request, url: URL) => Response | undefined | Promise<Response | undefined>;

function serve(client: ClientDetail, extra: Handler = () => undefined, data: ClientDeployments = ELIGIBLE): Handler {
  return async (request, url) => {
    const answer = await extra(request, url);
    if (answer) return answer;
    if (url.pathname === "/api/clients/" && request.method === "GET") return Response.json(page([client]));
    if (url.pathname === "/api/clients/c1/" && request.method === "GET") return Response.json(client);
    if (url.pathname === "/api/clients/c1/deployments/" && request.method === "GET") return Response.json(data);
    if (url.pathname === "/api/servers/" && request.method === "GET") return Response.json(page([SERVER, PLANNED]));
    // every release the panel knows: the dialog must not offer these
    if (url.pathname === "/api/releases/") return Response.json(page([{ id: "r9", tag: "v9.0.0" }]));
    return undefined;
  };
}

async function openDeploymentsTab(user: ReturnType<typeof userEvent.setup>) {
  await user.click(await screen.findByRole("button", { name: "Client A" }));
  const sheet = within(await screen.findByRole("dialog", { name: "Client A" }));
  await user.click(sheet.getByRole("tab", { name: "Deployments" }));
  return sheet;
}

async function openDeployDialog(user: ReturnType<typeof userEvent.setup>) {
  const sheet = await openDeploymentsTab(user);
  await user.click(await sheet.findByRole("button", { name: "Deploy" }));
  return within(await screen.findByRole("dialog", { name: "Deploy to Client A" }));
}

const DEPLOYER = ["clients.view", "servers.view", "deploy.uat"] as const;
const OWNER_ROLE = { roles: [{ id: "r0", name: "Owner", is_system: true }] };
const NEEDS_HUMAN = deployment({ state: "needs_human", result: "rollback_failed", exit_status: 21, started_at: "2026-12-08T09:58:00Z", confirm_until: null });

describe("Deploy on a client", () => {
  it("is hidden without a deploy permission: no tab, no menu entry, no deploy request, and the pages say no", async () => {
    const user = userEvent.setup();
    const { fetch, router } = renderApp("/clients", meWith("clients.view", "servers.view"), serve(CLIENT));
    expect(await screen.findByRole("link", { name: "Clients" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Deployments" })).toBeNull();
    await user.click(await screen.findByRole("button", { name: "Client A" }));
    const sheet = within(await screen.findByRole("dialog", { name: "Client A" }));
    expect(sheet.queryByRole("tab", { name: "Deployments" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Deploy" })).toBeNull();
    expect(requestsOf(fetch).filter((line) => line.includes("deployments"))).toEqual([]);
    await act(() => router.navigate("/deployments"));
    expect(await screen.findByText("You don't have access to this page")).toBeInTheDocument();
  });

  it("is hidden for the wrong stage: deploy.live alone sees a uat client's deployments but cannot deploy", async () => {
    const user = userEvent.setup();
    renderApp("/clients", meWith("clients.view", "servers.view", "deploy.live"), serve(CLIENT));
    const sheet = await openDeploymentsTab(user);
    expect(await sheet.findByRole("table", { name: "Deployments" })).toBeInTheDocument();
    expect(sheet.queryByRole("button", { name: "Deploy" })).toBeNull();
  });

  it("shows the menu entry to a deploy holder", async () => {
    renderApp("/", meWith("deploy.uat", "clients.view"));
    const operations = within(await screen.findByRole("region", { name: "Operations" }));
    expect(operations.getByRole("link", { name: "Deployments" })).toHaveAttribute("href", "/deployments");
  });

  it("offers only the releases the server says the client may receive, and only servers in service", async () => {
    const user = userEvent.setup();
    renderApp("/clients", meWith(...DEPLOYER), serve(CLIENT));
    const dialog = await openDeployDialog(user);
    const options = await optionsOf(user, dialog.getByRole("combobox", { name: "Release" }));
    expect(options.map((option) => option.name)).toEqual(["Choose a release", "v1.2.0 (published 7 Dec 2026)", "v1.1.0"]);
    expect(await dialog.findByRole("checkbox", { name: /server-one/ })).toBeInTheDocument();
    expect(dialog.getByText(/runs v1\.0\.0/)).toBeInTheDocument();
    expect(dialog.queryByRole("checkbox", { name: /server-planned/ })).toBeNull();
  });

  it("says so when no release may go to the client", async () => {
    const user = userEvent.setup();
    renderApp("/clients", meWith(...DEPLOYER), serve(CLIENT, undefined, { results: [], eligible_releases: [], server_warnings: {} }));
    const dialog = await openDeployDialog(user);
    expect(dialog.getByText(/No release can go to this client now/)).toBeInTheDocument();
    expect(dialog.getByText(/No release can go to this client now/).textContent).not.toMatch(/staging/);  // decision 39
    expect(dialog.queryByRole("button", { name: "Request deployment" })).toBeNull();
  });

  it("needs a reason, and shows the server's refusal of one", async () => {
    const user = userEvent.setup();
    renderApp("/clients", meWith(...DEPLOYER), serve(CLIENT, (request, url) => {
      if (url.pathname === "/api/clients/c1/deployments/" && request.method === "POST") {
        return Response.json({ status: 400, code: "invalid", message: "Invalid.", fields: { reason: ["Give a reason."] } }, { status: 400 });
      }
      return undefined;
    }));
    const dialog = await openDeployDialog(user);
    await chooseOption(user, dialog.getByRole("combobox", { name: "Release" }), /^v1\.2\.0/);
    await user.click(await dialog.findByRole("checkbox", { name: /server-one/ }));
    const submit = dialog.getByRole("button", { name: "Request deployment" });
    expect(submit).toBeDisabled();
    await user.type(dialog.getByRole("textbox", { name: "Reason" }), "   ");
    expect(submit).toBeDisabled();
    await user.type(dialog.getByRole("textbox", { name: "Reason" }), "x");
    await user.click(submit);
    expect(await dialog.findByText("Give a reason.")).toBeInTheDocument();
  });

  it("sends the request with a fresh code (step-up deploy.request), then opens the deployment", async () => {
    const user = userEvent.setup();
    const bodies: unknown[] = [];
    const proofs: unknown[] = [];
    let proven = false;
    const { router } = renderApp("/clients", meWith(...DEPLOYER), serve(CLIENT, async (request, url) => {
      if (url.pathname === "/api/auth/step-up/") {
        proofs.push(await request.json());
        proven = true;
        return new Response(null, { status: 204 });
      }
      if (url.pathname === "/api/clients/c1/deployments/" && request.method === "POST") {
        if (!proven) return apiError(403, "step_up_required", { purpose: "deploy.request" });
        bodies.push(await request.json());
        return Response.json({ id: "j1", deployments: [deployment({ state: "dry_running", dry_run_result: "", steps: undefined })] }, { status: 202 });
      }
      if (url.pathname === "/api/deployments/d1/") return Response.json(deployment({ state: "dry_running", dry_run_result: "", steps: [] }));
      return undefined;
    }));
    const dialog = await openDeployDialog(user);
    await chooseOption(user, dialog.getByRole("combobox", { name: "Release" }), /^v1\.2\.0/);
    await user.click(await dialog.findByRole("checkbox", { name: /server-one/ }));
    await user.type(dialog.getByRole("textbox", { name: "Reason" }), "monthly update");
    await user.click(dialog.getByRole("button", { name: "Request deployment" }));
    const stepUp = await screen.findByRole("dialog", { name: "Confirm it is you" });
    expect(stepUp).toHaveTextContent("Request a deployment of a release to a client's servers");
    await user.type(within(stepUp).getByLabelText("Authenticator code"), "123456");
    await user.click(within(stepUp).getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/deployments/d1"));
    expect(proofs).toEqual([{ purpose: "deploy.request", code: "123456" }]);
    expect(bodies).toEqual([{ release: "r2", servers: ["s1"], reason: "monthly update" }]);
    expect(await screen.findByText("The dry-run is running on the server. It changes nothing.")).toBeInTheDocument();
  });

  it("shows a pre-check refusal in plain words", async () => {
    const user = userEvent.setup();
    renderApp("/clients", meWith(...DEPLOYER), serve(CLIENT, (request, url) => {
      if (url.pathname === "/api/clients/c1/deployments/" && request.method === "POST") return apiError(409, "backup_stale");
      return undefined;
    }));
    const dialog = await openDeployDialog(user);
    await chooseOption(user, dialog.getByRole("combobox", { name: "Release" }), /^v1\.2\.0/);
    await user.click(await dialog.findByRole("checkbox", { name: /server-one/ }));
    await user.type(dialog.getByRole("textbox", { name: "Reason" }), "monthly update");
    await user.click(dialog.getByRole("button", { name: "Request deployment" }));
    expect(await dialog.findByText("The server has no successful nightly backup in the last 26 hours.")).toBeInTheDocument();
  });

  it("offers an Owner's first deploy with the features file when the API says so, with the slug and a fresh code", async () => {
    const user = userEvent.setup();
    const bodies: Record<string, unknown>[] = [];
    const proofs: unknown[] = [];
    let proven = false;
    let plain = 0;
    const offer = {
      file: "f1", version: 1800000000, sha256_prefix: "0123456789ab", modules: ["lecture_chapters"],
      expires_at: "2027-01-14T10:00:00Z", server: "s1", server_label: "server-one", release: "r2", tag: "v1.2.0",
    };
    const { router } = renderApp("/clients", meWith(...DEPLOYER), serve(CLIENT, async (request, url) => {
      if (url.pathname === "/api/auth/step-up/") {
        proofs.push(await request.json());
        proven = true;
        return new Response(null, { status: 204 });
      }
      if (url.pathname === "/api/clients/c1/deployments/" && request.method === "POST") {
        const body = await request.json() as Record<string, unknown>;
        if (!body.first_gated_file) plain += 1;
        if (!body.first_gated_file) return apiError(409, "features_file_not_confirmed", { first_gated_available: true, first_gated: offer });
        if (!proven) return apiError(403, "step_up_required", { purpose: "deploy.first_gated" });
        bodies.push(body);
        return Response.json({ id: "j1", deployments: [deployment({ kind: "first", state: "dry_running", steps: undefined })] }, { status: 202 });
      }
      if (url.pathname === "/api/deployments/d1/") return Response.json(deployment({ kind: "first", state: "dry_running", steps: [] }));
      return undefined;
    }));
    const dialog = await openDeployDialog(user);
    await chooseOption(user, dialog.getByRole("combobox", { name: "Release" }), /^v1\.2\.0/);
    await user.click(await dialog.findByRole("checkbox", { name: /server-one/ }));
    await user.type(dialog.getByRole("textbox", { name: "Reason" }), "first deploy");
    await user.click(dialog.getByRole("button", { name: "Request deployment" }));
    expect(await dialog.findByText(/the client has no confirmed features file/)).toBeInTheDocument();
    await user.click(await dialog.findByRole("button", { name: "First deploy with features file" }));
    const gated = within(await screen.findByRole("dialog", { name: "First deploy with features file" }));
    expect(gated.getByText("This server has never run a release. Gated modules stay OFF until the file is installed, " +
      "right after the deploy.")).toBeInTheDocument();
    expect(gated.getByText(/Version 1800000000/)).toHaveTextContent("Version 1800000000 · sha256 0123456789ab…");
    expect(gated.getByText("14 Jan 2027")).toBeInTheDocument();
    const submit = gated.getByRole("button", { name: "Request first deploy" });
    expect(submit).toBeDisabled();
    await user.type(gated.getByRole("textbox", { name: "Type client-a to confirm" }), "client-b");
    expect(submit).toBeDisabled();
    await user.clear(gated.getByRole("textbox", { name: "Type client-a to confirm" }));
    await user.type(gated.getByRole("textbox", { name: "Type client-a to confirm" }), "client-a");
    await user.click(submit);
    const stepUp = await screen.findByRole("dialog", { name: "Confirm it is you" });
    expect(stepUp).toHaveTextContent("Deploy a fresh server for the first time with its features file");
    // the dialog's submit never reaches the deploy form around it: no second plain request, the slug still typed
    expect(plain).toBe(1);
    expect(gated.getByRole("textbox", { name: "Type client-a to confirm", hidden: true })).toHaveValue("client-a");
    await user.type(within(stepUp).getByLabelText("Authenticator code"), "123456");
    await user.click(within(stepUp).getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/deployments/d1"));
    expect(proofs).toEqual([{ purpose: "deploy.first_gated", code: "123456" }]);
    expect(bodies).toEqual([{ release: "r2", servers: ["s1"], reason: "first deploy", first_gated_file: "f1", confirm: "client-a" }]);
  });

  it("does not offer the first deploy with the features file when the API does not", async () => {
    const user = userEvent.setup();
    renderApp("/clients", meWith(...DEPLOYER), serve(CLIENT, (request, url) => {
      if (url.pathname === "/api/clients/c1/deployments/" && request.method === "POST") {
        return apiError(409, "features_file_not_confirmed", { first_gated_available: false });
      }
      return undefined;
    }));
    const dialog = await openDeployDialog(user);
    await chooseOption(user, dialog.getByRole("combobox", { name: "Release" }), /^v1\.2\.0/);
    await user.click(await dialog.findByRole("checkbox", { name: /server-one/ }));
    await user.type(dialog.getByRole("textbox", { name: "Reason" }), "first deploy");
    await user.click(dialog.getByRole("button", { name: "Request deployment" }));
    expect(await dialog.findByText(/the client has no confirmed features file/)).toBeInTheDocument();
    expect(dialog.queryByRole("button", { name: "First deploy with features file" })).toBeNull();
  });

  it("warns on a server without the monitoring agent, and the request still goes ahead", async () => {
    const user = userEvent.setup();
    const bodies: unknown[] = [];
    const warned = { ...ELIGIBLE, server_warnings: { s1: ["backup_unverified_no_agent"] } };
    renderApp("/clients", meWith(...DEPLOYER), serve(CLIENT, async (request, url) => {
      if (url.pathname === "/api/auth/step-up/") return new Response(null, { status: 204 });
      if (url.pathname === "/api/clients/c1/deployments/" && request.method === "POST") {
        bodies.push(await request.json());
        return Response.json({ id: "j1", deployments: [deployment({ state: "dry_running", steps: undefined })] }, { status: 202 });
      }
      if (url.pathname === "/api/deployments/d1/") return Response.json(deployment({ state: "dry_running", steps: [] }));
      return undefined;
    }, warned));
    const dialog = await openDeployDialog(user);
    const text = "This server has no monitoring agent yet, so the panel cannot see its nightly backups. deploy.sh takes " +
      "its own backup before it changes anything.";
    const server = await dialog.findByRole("checkbox", { name: /server-one/ });
    expect(dialog.getByRole("note")).toHaveTextContent(text);
    expect(server).toHaveAccessibleDescription(text);
    await chooseOption(user, dialog.getByRole("combobox", { name: /Release/ }), /^v1\.2\.0/);
    await user.click(server);
    await user.type(dialog.getByRole("textbox", { name: "Reason" }), "first deploy");
    await user.click(dialog.getByRole("button", { name: "Request deployment" }));
    await waitFor(() => expect(bodies).toEqual([{ release: "r2", servers: ["s1"], reason: "first deploy" }]));
  });

  it("shows no warning on a server whose agent reports", async () => {
    const user = userEvent.setup();
    renderApp("/clients", meWith(...DEPLOYER), serve(CLIENT));
    const dialog = await openDeployDialog(user);
    const server = await dialog.findByRole("checkbox", { name: /server-one/ });
    expect(dialog.queryByRole("note")).toBeNull();
    expect(server).not.toHaveAccessibleDescription();
  });

  it("a live client: the live gate is closed, said plainly, and there is no form", async () => {
    const user = userEvent.setup();
    const { fetch } = renderApp("/clients", meWith("clients.view", "servers.view", "deploy.live"), serve(LIVE));
    const dialog = await openDeployDialog(user);
    expect(dialog.getByRole("note")).toHaveTextContent("The live gate is closed.");
    expect(dialog.getByRole("note")).toHaveTextContent(/Live clients cannot be deployed to yet/);
    expect(dialog.queryByRole("combobox", { name: "Release" })).toBeNull();
    expect(dialog.queryByRole("button", { name: "Request deployment" })).toBeNull();
    expect(requestsOf(fetch).filter((line) => line.startsWith("POST"))).toEqual([]);
  });

  it("a client that may not receive updates says why, with no form", async () => {
    const user = userEvent.setup();
    renderApp("/clients", meWith(...DEPLOYER), serve({ ...CLIENT, status: "suspended", update_eligibility: { allowed: false, reason: "client_suspended" } }));
    const dialog = await openDeployDialog(user);
    expect(dialog.getByRole("note")).toHaveTextContent("The client is suspended: no updates.");
    expect(dialog.queryByRole("button", { name: "Request deployment" })).toBeNull();
  });

  it("lists the client's deployments on the sheet", async () => {
    const user = userEvent.setup();
    const data: ClientDeployments = {
      ...ELIGIBLE,
      results: [{
        id: "j1", client: "c1", release: "r2", tag: "v1.2.0", requested_by: "op@example.test", reason: "monthly update",
        state: "done", created_at: "2026-12-08T09:54:00Z", deployments: [deployment({ state: "verified" })],
      }],
    };
    renderApp("/clients", meWith(...DEPLOYER), serve(CLIENT, undefined, data));
    const sheet = await openDeploymentsTab(user);
    const table = await sheet.findByRole("table", { name: "Deployments" });
    expect(within(table).getByRole("link", { name: "v1.2.0" })).toHaveAttribute("href", "/deployments/d1");
    expect(within(table).getByText("to server-one")).toBeInTheDocument();
    expect(within(table).getByText("Deployed")).toBeInTheDocument();
    expect(within(table).getAllByRole("columnheader").map((header) => header.textContent)).toEqual(["Release", "State"]);
  });
});

function servePage(rows: Deployment | Deployment[], extra: Handler = () => undefined): { handler: Handler; gets: () => number } {
  let n = 0;
  const list = Array.isArray(rows) ? rows : [rows];
  return {
    gets: () => n,
    handler: async (request, url) => {
      const answer = await extra(request, url);
      if (answer) return answer;
      if (url.pathname === "/api/deployments/d1/" && request.method === "GET") {
        const row = list[Math.min(n, list.length - 1)]!;
        n += 1;
        return Response.json(row);
      }
      return undefined;
    },
  };
}

describe("The deployment page", () => {
  afterEach(() => vi.useRealTimers());

  it.each([
    ["dry_running", { state: "dry_running", dry_run_result: "", steps: [] }, ["Dry-run", "The dry-run is running on the server. It changes nothing."]],
    ["dry-run ok", { state: "awaiting_confirmation" }, ["Awaiting confirmation", "The dry-run passed: deploy.sh's plan is below.", "Preflight"]],
    ["dry_run_failed", { state: "dry_run_failed", dry_run_result: "lock_busy", confirm_until: null, steps: [step("dry_run", 0, "lock", "failed", 3)] },
      ["Dry-run failed", "Another run held the server's deploy lock (exit 3). Nothing changed.", "exit 3"]],
    ["approved", { state: "approved" }, ["Confirmed", "Start the run"]],
    ["queued", { state: "queued", confirm_until: null }, ["Queued", "Queued: waiting for the SSH worker to pick the run up."]],
    ["running", { state: "running", confirm_until: null, started_at: "2026-12-08T09:58:00Z", steps: [...DRY_STEPS, step("run", 0, "preflight"), step("run", 1, "backup")] },
      ["Running", "Pre-deploy backup", "More steps show as they arrive."]],
    ["verified", { state: "verified", result: "deployed", exit_status: 0, running_version: "v1.2.0", started_at: "2026-12-08T09:58:00Z", finished_at: "2026-12-08T09:59:00Z", pull_access_revoked: true, confirm_until: null },
      ["Deployed", "deploy.sh deployed the release.", "v1.2.0", "yes, confirmed"]],
    ["degraded", { state: "degraded", result: "deployed", exit_status: 0, started_at: "2026-12-08T09:58:00Z", confirm_until: null },
      ["Verify failed", "Alert raised:", "Warning"]],
    ["verified_rolled_back", { state: "verified_rolled_back", result: "rolled_back", exit_status: 20, running_version: "v1.0.0", started_at: "2026-12-08T09:58:00Z", confirm_until: null },
      ["Rolled back", "The new version failed its checks and was rolled back (exit 20). The previous version runs.", "Warning"]],
    ["unknown", { state: "unknown", result: "lost", lost: true, started_at: "2026-12-08T09:58:00Z", confirm_until: null, pull_access_revoked: false },
      ["Unknown", "The SSH session was lost. What runs is unknown until reconciled.", "Critical", "Reconcile", "not confirmed (alert raised)"]],
    ["needs_human", { state: "needs_human", result: "rollback_failed", exit_status: 21, started_at: "2026-12-08T09:58:00Z", confirm_until: null },
      ["Needs a person", "Critical", "Reconcile"]],
    ["cancelled", { state: "cancelled", confirm_until: null }, ["Cancelled", "Cancelled before the run. Nothing changed on the server."]],
    ["expired", { state: "expired", confirm_until: null }, ["Expired"]],
    ["refused by the worker", { state: "failed_nothing_changed", refusal: "requester_session_ended", result: "", confirm_until: null },
      ["Failed, nothing changed", "Checked again before the run"]],
    ["refused by a pre-check", { state: "failed_nothing_changed", refusal: "host_hold", confirm_until: null },
      ["The SSH channel can be used (host key, no hold, a deploy key)", "The server's address or host key changed less than an hour ago: SSH waits until the hold ends."]],
    ["blocked by the migration gate", { state: "blocked_by_migration_gate", result: "migration_gate", exit_status: 13, started_at: "2026-12-08T09:58:00Z", confirm_until: null },
      ["Blocked by the migration gate", "The migration gate blocked the release (exit 13). Nothing was migrated."]],
    ["failed after migrate", { state: "failed_after_migrate", result: "migrate", exit_status: 14, started_at: "2026-12-08T09:58:00Z", confirm_until: null },
      ["Failed after migrating"]],
    ["verifying", { state: "verifying", result: "deployed", exit_status: 0, started_at: "2026-12-08T09:58:00Z", confirm_until: null }, ["Verifying"]],
    ["reconciled", { state: "reconciled", result: "succeeded_unrecorded", running_version: "v1.2.0", confirm_until: null }, ["Reconciled", "Reconciled: the server reports the target version, steadily."]],
    ["closed", { state: "closed", kind: "reconcile", reconciles: "d0", confirm_until: null }, ["Closed", "The deployment this reconciles"]],
  ] as [string, Partial<Deployment>, string[]][])("renders %s", async (_name, fields, texts) => {
    vi.useFakeTimers({ shouldAdvanceTime: true, now: NOW });
    renderApp("/deployments/d1", meWith(...DEPLOYER), servePage(deployment(fields)).handler);
    expect(await screen.findByRole("heading", { name: /v1\.2\.0 to server-one/ })).toBeInTheDocument();
    for (const text of texts) expect(screen.getAllByText(text, { exact: false }).length).toBeGreaterThan(0);
  });

  it("lists the pre-checks, and skips those a first deploy and a reconcile do not run", async () => {
    renderApp("/deployments/d1", meWith(...DEPLOYER), servePage(deployment({ kind: "first", state: "cancelled" })).handler);
    const checks = within(await screen.findByRole("list", { name: "Pre-checks" }));
    expect(checks.getByText("The client may receive updates")).toBeInTheDocument();
    expect(checks.getByText("First deploy: the server runs no version yet.")).toBeInTheDocument();
    expect(checks.getAllByText(": passed").length).toBe(7);
    expect(checks.getAllByText(": skipped").length).toBe(2);
  });

  it("an update that went ahead without the monitoring agent shows the backup line as a warning, not a pass", async () => {
    renderApp("/deployments/d1", meWith(...DEPLOYER), servePage(deployment({ state: "verifying", backup_unverified_no_agent: true })).handler);
    const checks = within(await screen.findByRole("list", { name: "Pre-checks" }));
    const line = checks.getByText("The server is up and has a fresh nightly backup").closest("li")!;
    expect(line).toHaveTextContent(": warning");
    expect(line).not.toHaveTextContent(": passed");
    expect(line).toHaveTextContent(/^.*Not verified: no monitoring agent\. This server has no monitoring agent yet/);
    expect(checks.getAllByText(": passed").length).toBe(8);
    expect(checks.getAllByText(": warning").length).toBe(1);
  });

  it("says how many warnings the passed checks carry, pluralised", async () => {
    renderApp("/deployments/d1", meWith(...DEPLOYER), servePage(deployment({ state: "verifying", backup_unverified_no_agent: true })).handler);
    const card = within((await screen.findByRole("list", { name: "Pre-checks" })).parentElement!);
    expect(card.getByText(/^Every check passed \(1 warning\) when this deployment was requested\./)).toBeInTheDocument();
  });

  it("says only that every check passed when there is no warning", async () => {
    renderApp("/deployments/d1", meWith(...DEPLOYER), servePage(deployment({ state: "verifying" })).handler);
    const card = within((await screen.findByRole("list", { name: "Pre-checks" })).parentElement!);
    expect(card.getByText(/^Every check passed when this deployment was requested\./)).toBeInTheDocument();
    expect(card.queryByText(/warning/)).toBeNull();
  });

  it("a passed dry-run reads as success, never as a refusal", async () => {
    renderApp("/deployments/d1", meWith(...DEPLOYER), servePage(deployment({ state: "verifying", dry_run_result: "dry_run_ok" })).handler);
    const card = within(await screen.findByRole("region", { name: "Dry-run" }));
    const result = card.getByText("The dry-run passed: deploy.sh's plan is below.").closest("p")!;
    expect(result).toHaveAttribute("data-dry-run", "passed");
    expect(result).toHaveClass("text-green-800");
    expect(card.queryByText(/Refused or stopped/)).toBeNull();
  });

  it("a failed dry-run reads as a stop", async () => {
    renderApp("/deployments/d1", meWith(...DEPLOYER), servePage(deployment({ state: "dry_run_failed", dry_run_result: "preflight", confirm_until: null })).handler);
    const card = within(await screen.findByRole("region", { name: "Dry-run" }));
    const result = card.getByText("deploy.sh's preflight failed (exit 4). Nothing changed.").closest("p")!;
    expect(result).toHaveAttribute("data-dry-run", "stopped");
    expect(result).toHaveClass("text-red-700");
  });

  it("an update with the agent passes the backup line", async () => {
    renderApp("/deployments/d1", meWith(...DEPLOYER), servePage(deployment({ state: "verifying" })).handler);
    const checks = within(await screen.findByRole("list", { name: "Pre-checks" }));
    expect(checks.getByText("The server is up and has a fresh nightly backup").closest("li")).toHaveTextContent(": passed");
    expect(checks.queryByText(": warning")).toBeNull();
  });

  it("a reconcile skips the backup line, flagged or not", async () => {
    const row = deployment({ state: "closed", kind: "reconcile", reconciles: "d0", confirm_until: null, backup_unverified_no_agent: true });
    renderApp("/deployments/d1", meWith(...DEPLOYER), servePage(row).handler);
    const checks = within(await screen.findByRole("list", { name: "Pre-checks" }));
    expect(checks.getByText("The server is up and has a fresh nightly backup").closest("li")).toHaveTextContent(": skipped");
    expect(checks.queryByText(": warning")).toBeNull();
  });

  it("names no staging check, and still explains a past deployment refused by the retired staging code", async () => {
    renderApp("/deployments/d1", meWith(...DEPLOYER), servePage(deployment({ state: "cancelled", refusal: "release_not_staging_verified" })).handler);
    const checks = within(await screen.findByRole("list", { name: "Pre-checks" }));
    expect(checks.getByText("The release is available, mirrored, built for the client and within the pin")).toBeInTheDocument();
    expect(checks.queryByText(/verified on staging/)).toBeNull();
    expect(checks.getByText("Checked again before the run")).toBeInTheDocument();
    expect(checks.getByText("Verify this release on the internal staging client first.")).toBeInTheDocument();
  });

  it("confirm needs the exact slug and sends step-up deploy.confirm; the requester's session note shows while it waits", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true, now: NOW });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    const bodies: unknown[] = [];
    const proofs: unknown[] = [];
    let proven = false;
    renderApp("/deployments/d1", meWith(...DEPLOYER), servePage(deployment(), async (request, url) => {
      if (url.pathname === "/api/auth/step-up/") {
        proofs.push(await request.json());
        proven = true;
        return new Response(null, { status: 204 });
      }
      if (url.pathname === "/api/deployments/d1/confirm/") {
        if (!proven) return apiError(403, "step_up_required", { purpose: "deploy.confirm" });
        bodies.push(await request.json());
        return Response.json(deployment({ state: "approved" }));
      }
      return undefined;
    }).handler);
    expect(await screen.findByText(/requester's session must stay open/)).toBeInTheDocument();
    expect(screen.getByText(/Before 8 Dec 2026, 12:25 Cairo time/)).toBeInTheDocument();
    const box = screen.getByRole("textbox", { name: "Type client-a to confirm" });
    const confirm = screen.getByRole("button", { name: "Confirm deployment" });
    await user.type(box, "client-");
    expect(confirm).toBeDisabled();
    await user.type(box, "b");
    expect(confirm).toBeDisabled();
    await user.clear(box);
    await user.type(box, "client-a");
    expect(confirm).toBeEnabled();
    await user.click(confirm);
    const stepUp = await screen.findByRole("dialog", { name: "Confirm it is you" });
    expect(stepUp).toHaveTextContent("Confirm a deployment after its dry-run");
    await user.type(within(stepUp).getByLabelText("Authenticator code"), "123456");
    await user.click(within(stepUp).getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(bodies).toEqual([{ confirm: "client-a" }]));
    expect(proofs).toEqual([{ purpose: "deploy.confirm", code: "123456" }]);
  });

  it("only the requester may confirm", async () => {
    renderApp("/deployments/d1", meWith(...DEPLOYER), servePage(deployment({ requested_by: "someone@example.test" })).handler);
    expect(await screen.findByText("Only the requester (someone@example.test) can confirm this deployment.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Confirm deployment" })).toBeNull();
  });

  it("the countdown runs down and expires: no confirming after it", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true, now: NOW });
    renderApp("/deployments/d1", meWith(...DEPLOYER), servePage(deployment({ confirm_until: new Date(NOW + 3000).toISOString() })).handler);
    expect(await screen.findByLabelText(/^0:0[23] left$/)).toBeInTheDocument();
    await act(async () => { await vi.advanceTimersByTimeAsync(4000); });
    expect(await screen.findByText(/The 30 minutes after the dry-run have passed/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Confirm deployment" })).toBeDisabled();
    expect(screen.getByRole("textbox", { name: "Type client-a to confirm" })).toBeDisabled();
  });

  it("starts the run, and a refusal of it reads in plain words", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true, now: NOW });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    const sent: string[] = [];
    renderApp("/deployments/d1", meWith(...DEPLOYER), servePage(deployment({ state: "approved" }), (request, url) => {
      if (url.pathname === "/api/deployments/d1/run/") {
        sent.push(request.method);
        return sent.length === 1 ? apiError(409, "expired") : Response.json(deployment({ state: "queued" }), { status: 202 });
      }
      return undefined;
    }).handler);
    await user.click(await screen.findByRole("button", { name: "Start the run" }));
    expect(await screen.findByText("The dry-run is more than 30 minutes old. Request the deployment again.")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Start the run" }));
    await waitFor(() => expect(sent).toEqual(["POST", "POST"]));
  });

  it("cancels before the run, and offers no cancel once it runs", async () => {
    const user = userEvent.setup();
    const sent: string[] = [];
    renderApp("/deployments/d1", meWith(...DEPLOYER), servePage(deployment({ state: "queued" }), (request, url) => {
      if (url.pathname === "/api/deployments/d1/cancel/") {
        sent.push(request.method);
        return Response.json(deployment({ state: "cancelled" }));
      }
      return undefined;
    }).handler);
    await user.click(await screen.findByRole("button", { name: "Cancel deployment" }));
    const dialog = within(await screen.findByRole("alertdialog", { name: "Cancel this deployment?" }));
    await user.click(dialog.getByRole("button", { name: "Cancel deployment" }));
    await waitFor(() => expect(sent).toEqual(["POST"]));
  });

  it("offers no cancel while running and no reconcile without the stage's permission", async () => {
    renderApp("/deployments/d1", meWith("clients.view", "deploy.live"), servePage(deployment({ state: "unknown", result: "lost", confirm_until: null })).handler);
    expect(await screen.findByRole("heading", { name: /v1\.2\.0 to server-one/ })).toHaveTextContent("Unknown");
    expect(screen.queryByRole("button", { name: "Reconcile" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Cancel deployment" })).toBeNull();
  });

  it("reconciles an unknown deployment with step-up deploy.reconcile, then opens the re-run", async () => {
    const user = userEvent.setup();
    const proofs: unknown[] = [];
    let proven = false;
    const { router } = renderApp("/deployments/d1", meWith(...DEPLOYER), servePage(deployment({ state: "needs_human", result: "lost", confirm_until: null }), async (request, url) => {
      if (url.pathname === "/api/auth/step-up/") {
        proofs.push(await request.json());
        proven = true;
        return new Response(null, { status: 204 });
      }
      if (url.pathname === "/api/deployments/d1/reconcile/") {
        if (!proven) return apiError(403, "step_up_required", { purpose: "deploy.reconcile" });
        return Response.json(deployment({ id: "d2", kind: "reconcile", reconciles: "d1", state: "dry_running" }), { status: 202 });
      }
      if (url.pathname === "/api/deployments/d2/") return Response.json(deployment({ id: "d2", kind: "reconcile", reconciles: "d1", state: "dry_running" }));
      return undefined;
    }).handler);
    await user.click(await screen.findByRole("button", { name: "Reconcile" }));
    const stepUp = await screen.findByRole("dialog", { name: "Confirm it is you" });
    expect(stepUp).toHaveTextContent("Re-run a lost or unclear deployment (reconcile)");
    await user.type(within(stepUp).getByLabelText("Authenticator code"), "123456");
    await user.click(within(stepUp).getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/deployments/d2"));
    expect(proofs).toEqual([{ purpose: "deploy.reconcile", code: "123456" }]);
  });

  it("lets an Owner run a deploy that needs a person again: the slug typed, step-up deploy.confirm, then the new run (FINDING-10)", async () => {
    const user = userEvent.setup();
    const proofs: unknown[] = [];
    const bodies: unknown[] = [];
    let proven = false;
    const owner = { ...meWith(...DEPLOYER), ...OWNER_ROLE };
    const queued = deployment({ id: "d2", kind: "reconcile", reconciles: "d1", state: "queued", dry_run_result: "rerun", confirm_until: null, confirmed_by: "Sample Owner", steps: [] });
    const { router } = renderApp("/deployments/d1", owner, servePage(NEEDS_HUMAN, async (request, url) => {
      if (url.pathname === "/api/auth/step-up/") {
        proofs.push(await request.json());
        proven = true;
        return new Response(null, { status: 204 });
      }
      if (url.pathname === "/api/deployments/d1/rerun/") {
        bodies.push(await request.clone().json());
        if (!proven) return apiError(403, "step_up_required", { purpose: "deploy.confirm" });
        return Response.json(queued, { status: 202 });
      }
      if (url.pathname === "/api/deployments/d2/") return Response.json(queued);
      return undefined;
    }).handler);
    const card = await screen.findByRole("region", { name: "Run the deploy again" });
    expect(card).toHaveTextContent("There is no dry-run first.");
    expect(card).toHaveTextContent("the client is free again once the run is verified");
    expect(card).toHaveTextContent("If the run is refused before it starts, nothing changes here.");
    const button = within(card).getByRole("button", { name: "Run the deploy again" });
    expect(button).toBeDisabled();
    await user.type(within(card).getByLabelText("Type client-a to run it again"), "client-b");
    expect(button).toBeDisabled();
    await user.clear(within(card).getByLabelText("Type client-a to run it again"));
    await user.type(within(card).getByLabelText("Type client-a to run it again"), "client-a");
    await user.click(button);
    const stepUp = await screen.findByRole("dialog", { name: "Confirm it is you" });
    // the purpose stays deploy.confirm; the dialog's words are the re-run's own (no "after its dry-run")
    expect(stepUp).toHaveTextContent("Run a deployment again");
    expect(stepUp).not.toHaveTextContent("after its dry-run");
    await user.type(within(stepUp).getByLabelText("Authenticator code"), "123456");
    await user.click(within(stepUp).getByRole("button", { name: "Confirm" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/deployments/d2"));
    expect(proofs).toEqual([{ purpose: "deploy.confirm", code: "123456" }]);
    expect(bodies.at(-1)).toEqual({ confirm: "client-a" });
    expect(await screen.findByText("No dry-run: an Owner ran the deploy again after it needed a person.")).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1 }).parentElement).toHaveTextContent("run again by Sample Owner");
  });

  it("a re-run the worker refused names the Owner who ran it again", async () => {
    const refused = deployment({ id: "d1", kind: "reconcile", reconciles: "d0", state: "failed_nothing_changed", dry_run_result: "rerun",
      refusal: "requester_session_ended", confirmed_by: "Sample Owner", confirm_until: null });
    renderApp("/deployments/d1", meWith(...DEPLOYER), servePage(refused).handler);
    expect(await screen.findAllByText(/^The session of the Owner who ran it again ended before the run was picked up/)).not.toHaveLength(0);
    expect(screen.queryByText(/The requester's session ended/)).toBeNull();
  });

  it("offers Run the deploy again to Owners only, and only when the deployment needs a person", async () => {
    renderApp("/deployments/d1", meWith(...DEPLOYER), servePage(NEEDS_HUMAN).handler);
    expect(await screen.findByRole("button", { name: "Reconcile" })).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Run the deploy again" })).toBeNull();
  });

  it.each(["unknown", "verified", "closed"])("an Owner sees no Run the deploy again on a %s deployment", async (state) => {
    renderApp("/deployments/d1", { ...meWith(...DEPLOYER), ...OWNER_ROLE }, servePage(deployment({ state, confirm_until: null })).handler);
    expect(await screen.findByRole("heading", { name: /v1\.2\.0 to server-one/ })).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Run the deploy again" })).toBeNull();
  });

  it.each([
    ["reconcile_busy", 409, "A reconcile or a re-run of this deployment is already active."],
    ["owner_required", 403, "Only an Owner can run a deploy again."],
    ["wrong_state", 409, "This deployment is no longer at that step. The page has been refreshed."],
  ])("says why a re-run was refused (%s)", async (code, status, text) => {
    const user = userEvent.setup();
    renderApp("/deployments/d1", { ...meWith(...DEPLOYER), ...OWNER_ROLE }, servePage(NEEDS_HUMAN, (_request, url) =>
      url.pathname === "/api/deployments/d1/rerun/" ? apiError(status, code) : undefined).handler);
    const card = await screen.findByRole("region", { name: "Run the deploy again" });
    await user.type(within(card).getByLabelText("Type client-a to run it again"), "client-a");
    await user.click(within(card).getByRole("button", { name: "Run the deploy again" }));
    expect(await within(card).findByText(text)).toBeInTheDocument();
  });

  it("a live client's deployment shows the closed live gate and no Confirm", async () => {
    renderApp("/deployments/d1", meWith("clients.view", "deploy.live"), servePage(deployment({ stage: "live" })).handler);
    expect(await screen.findByText("The live gate is closed.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Confirm deployment" })).toBeNull();
    expect(screen.queryByRole("textbox", { name: /to confirm/ })).toBeNull();
  });

  it("polls while the deployment can change, shows steps as they arrive, and stops once it is final", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true, now: NOW });
    const running = { state: "running", confirm_until: null, started_at: "2026-12-08T09:58:00Z" } as const;
    const served = servePage([
      deployment({ ...running, steps: [...DRY_STEPS, step("run", 0, "preflight")] }),
      deployment({ ...running, steps: [...DRY_STEPS, step("run", 0, "preflight"), step("run", 1, "switch")] }),
      deployment({ state: "verified", result: "deployed", exit_status: 0, confirm_until: null, started_at: "2026-12-08T09:58:00Z" }),
    ]);
    renderApp("/deployments/d1", meWith(...DEPLOYER), served.handler);
    const runSteps = await screen.findByRole("list", { name: "Run steps" });
    expect(within(runSteps).getAllByRole("listitem")).toHaveLength(1);
    await act(async () => { await vi.advanceTimersByTimeAsync(POLL_MS); });
    await waitFor(() => expect(within(screen.getByRole("list", { name: "Run steps" })).getAllByRole("listitem")).toHaveLength(2));
    expect(screen.getByText("Updating every 5 seconds")).toBeInTheDocument();
    await act(async () => { await vi.advanceTimersByTimeAsync(POLL_MS); });
    expect(await screen.findByText("Deployed and verified: the server reports the new version.")).toBeInTheDocument();
    const seen = served.gets();
    expect(seen).toBe(3);
    await act(async () => { await vi.advanceTimersByTimeAsync(POLL_MS * 4); });
    expect(served.gets()).toBe(seen);
    expect(screen.queryByText("Updating every 5 seconds")).toBeNull();
  });

  it("an unclear end is refreshed slowly, so a forgotten tab does not keep the session alive", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true, now: NOW });
    const unclear = { state: "needs_human", result: "unknown", confirm_until: null, started_at: "2026-12-08T09:58:00Z" } as const;
    const served = servePage([deployment(unclear), deployment(unclear), deployment(unclear)]);
    renderApp("/deployments/d1", meWith(...DEPLOYER), served.handler);
    expect(await screen.findByText("Updating every 30 seconds while this tab is open in front")).toBeInTheDocument();
    const seen = served.gets();
    await act(async () => { await vi.advanceTimersByTimeAsync(POLL_MS * 3); });
    expect(served.gets()).toBe(seen);
    await act(async () => { await vi.advanceTimersByTimeAsync(UNCLEAR_POLL_MS); });
    await waitFor(() => expect(served.gets()).toBe(seen + 1));
  });

  it("shows parsed steps only: no output text reaches the page", async () => {
    const row = deployment({ steps: [{ ...step("dry_run", 0, "preflight"), output: "app=/opt/edtech/x" } as DeploymentStep] });
    renderApp("/deployments/d1", meWith(...DEPLOYER), servePage(row).handler);
    expect(await screen.findByRole("list", { name: "Dry-run steps" })).toBeInTheDocument();
    expect(document.body.textContent).not.toContain("/opt/edtech");
  });

  // (the backend's static guard, tests/guards, scans every frontend file for browser storage)
  it("writes nothing to browser storage", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true, now: NOW });
    const setItem = vi.spyOn(Storage.prototype, "setItem");
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
    renderApp("/deployments/d1", meWith(...DEPLOYER), servePage(deployment()).handler);
    await user.type(await screen.findByRole("textbox", { name: "Type client-a to confirm" }), "client-a");
    expect(setItem).not.toHaveBeenCalled();
  });
});

describe("The deployments list", () => {
  it("shows client, release, server, state, requester, created and finished, with no export", async () => {
    const rows = [
      deployment({ state: "verified", finished_at: "2026-12-08T09:59:00Z" }),
      deployment({ id: "d2", server: "s2", server_label: "server-two", state: "unknown" }),
    ];
    renderApp("/deployments", meWith(...DEPLOYER), (_request, url) => (url.pathname === "/api/deployments/" ? Response.json({ results: rows }) : undefined));
    const table = await screen.findByRole("table", { name: "Deployments" });
    const headers = within(table).getAllByRole("columnheader").map((header) => header.textContent);
    expect(headers).toEqual(["Client", "Release and server", "State", "Requested by", "Created"]);
    expect(within(table).getAllByRole("link", { name: "Client A" })[0]).toHaveAttribute("href", "/deployments/d1");
    expect(within(table).getAllByRole("link", { name: "v1.2.0" })[1]).toHaveAttribute("href", "/deployments/d2");
    expect(within(table).getByText("to server-two")).toBeInTheDocument();
    expect(within(table).getAllByText("op@example.test")).toHaveLength(2);
    expect(within(table).getAllByText(/^finished/)).toHaveLength(2);
    expect(within(table).getAllByText("not yet")).toHaveLength(1);
    expect(within(table).getByText("Unknown")).toBeInTheDocument();
    expect(screen.getByText("Showing 1 to 2 of 2 deployments")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /export|download|csv|copy|print/i })).toBeNull();
  });
});
