import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { apiError, meWith, page } from "@/test/api";
import { readFrontendFile } from "@/test/files";
import { renderApp } from "@/test/renderApp";

import type { Server } from "./fleetApi";
import { PREPARE_FAILURE_TEXT, abandonRefusalText, prepareFailureText } from "./prepareCodes";
import type { PrepareRun, PrepareView } from "./prepareApi";

const OWNER = { ...meWith("servers.view", "servers.manage"), roles: [{ id: "r0", name: "Owner", is_system: true }] };
const PIN = "SHA256:" + "Ab3".repeat(14) + "x";
const PUBLIC = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAI" + "Q".repeat(43) + " cp-bootstrap-fresh-box";

const SERVER: Server = {
  id: "s1", label: "fresh-box", provider: "Provider X", provider_ref: "", plan: "small", region: "eu", address: "198.51.100.7",
  os: "Ubuntu 24.04 LTS", vcpu: 2, ram_mb: 4096, disk_gb: 80, status: "planned", renewal_date: null, ssh_host_key_fingerprint: "",
  notes: "", client: "c1", client_name: "Sample Client", installed_release: null, installed_release_tag: null, installed_recorded_at: null,
  installed_attention: null, maintenance: null, archived_at: null, version: 3,
  created_at: "2026-01-01T00:00:00Z", updated_at: "2026-01-01T00:00:00Z",
};

const VIEW: PrepareView = {
  server: {
    id: "s1", label: "fresh-box", status: "planned", address: "198.51.100.7", ssh_host_key_fingerprint: "", host_hold_until: null,
    client: { id: "c1", name: "Sample Client", slug: "client-a" }, archived: false,
  },
  provisioning_key: { public_key: PUBLIC, fingerprint: "SHA256:" + "k".repeat(43), expires_at: "2026-12-17T10:00:00Z" },
  edtech_ops_key: { fingerprint: "SHA256:" + "o".repeat(43) },
  from_configured: true,
  releases: [{ id: "r1", tag: "v1.3.0" }],
  refused_releases: [],
  host_commands: {
    provisioning_key: "docker compose -f deploy/compose.prod.yml exec ssh-worker python manage.py ssh_key generate --server fresh-box --kind bootstrap",
    edtech_ops_key: "docker compose -f deploy/compose.prod.yml exec ssh-worker python manage.py ssh_key generate --server fresh-box",
  },
  prepare: null,
};

function run(overrides: Partial<PrepareRun>): PrepareRun {
  return {
    id: "p1", state: "requested", failure_code: "", release: { id: "r1", tag: "v1.3.0" }, presented_fingerprint: "",
    confirmed_fingerprint: "", created_at: "2026-12-16T09:00:00Z", confirmed_at: null, started_at: null, finished_at: null,
    deadline: null, exit_status: null, lost: false,
    result: { status: "", exit_code: null, changed: null, floor: "", release_key: "", reason: "" },
    log: "", baseline: null, baseline_exit_status: null, baseline_log: "", root_line_removed: false,
    abandoned_at: null, abandoned_automatically: false, abandon: { refusal: "wrong_state", auto_at: null },
    app_dir: "/opt/edtech/client-a", version: 1, ...overrides,
  };
}

type Handler = (request: Request, url: URL) => Response | undefined | Promise<Response | undefined>;

function serve(view: () => PrepareView, extra: Handler = () => undefined, server: Server = SERVER): Handler {
  return async (request, url) => {
    const answer = await extra(request, url);
    if (answer) return answer;
    if (url.pathname === "/api/servers/" && request.method === "GET") return Response.json(page([server]));
    if (url.pathname === "/api/servers/s1/" && request.method === "GET") return Response.json(server);
    if (url.pathname === "/api/clients/choices/") return Response.json({ results: [], truncated: false });
    if (url.pathname === "/api/servers/s1/prepare/" && request.method === "GET") return Response.json(view());
    return undefined;
  };
}

async function openPrepare(user: ReturnType<typeof userEvent.setup>) {
  await user.click(await screen.findByRole("button", { name: "fresh-box" }));
  const sheet = within(await screen.findByRole("dialog", { name: "fresh-box" }));
  await user.click(await sheet.findByRole("button", { name: "Prepare server" }));
  const dialog = within(await screen.findByRole("dialog", { name: "Prepare fresh-box" }));
  // the state has arrived: one of the steps is shown (a slow runner may still be loading it)
  await waitFor(() => expect(dialog.queryAllByText(STEP_MARKS).length).toBeGreaterThan(0));
  return dialog;
}

const STEP_MARKS = /^(1\. Add the panel|Confirm the server|Run the setup$|Reading the server|Running the setup|Running the server baseline|Removing the panel|.* is prepared\.$|The prepare failed\.$|The setup worked|This prepare was abandoned\.$|The prepare was abandoned)/;

describe("Prepare server", () => {
  it("is offered to an Owner only, on a planned or provisioned server", async () => {
    const user = userEvent.setup();
    renderApp("/servers", meWith("servers.view", "servers.manage", "servers.set_host_key"), serve(() => VIEW));
    await user.click(await screen.findByRole("button", { name: "fresh-box" }));
    const sheet = within(await screen.findByRole("dialog", { name: "fresh-box" }));
    await sheet.findByText("Address and SSH host key");
    expect(sheet.queryByRole("button", { name: "Prepare server" })).toBeNull();
  });

  it("is not offered on a ready server", async () => {
    const user = userEvent.setup();
    renderApp("/servers", OWNER, serve(() => VIEW, undefined, { ...SERVER, status: "ready" }));
    await user.click(await screen.findByRole("button", { name: "fresh-box" }));
    const sheet = within(await screen.findByRole("dialog", { name: "fresh-box" }));
    await sheet.findByText("Address and SSH host key");
    expect(sheet.queryByRole("button", { name: "Prepare server" })).toBeNull();
  });

  it("shows the key to add and asks for the server's name and a fresh code", async () => {
    const user = userEvent.setup();
    const bodies: unknown[] = [];
    const proofs: unknown[] = [];
    let current = VIEW;
    let proven = false;
    renderApp("/servers", OWNER, serve(() => current, async (request, url) => {
      if (url.pathname === "/api/auth/step-up/") {
        proofs.push(await request.json());
        proven = true;
        return new Response(null, { status: 204 });
      }
      if (url.pathname === "/api/servers/s1/prepare/" && request.method === "POST") {
        if (!proven) return apiError(403, "step_up_required", { purpose: "deploy.provision" });
        bodies.push(await request.json());
        current = { ...VIEW, prepare: run({ state: "requested" }) };
        return Response.json(current, { status: 202 });
      }
      return undefined;
    }));
    const dialog = await openPrepare(user);
    expect(dialog.getByText(PUBLIC)).toBeVisible();
    expect(dialog.getByText("Before you start: a fresh Ubuntu 24.04 server, with root key login on.")).toBeVisible();
    expect(dialog.getByText(/first runs the platform's server baseline/)).toBeVisible();
    expect(dialog.getByText(/Add this one line to/)).toHaveTextContent("/root/.ssh/authorized_keys");
    expect(dialog.queryByRole("button", { name: /copy/i })).toBeNull(); // decision 22: no copy button
    const submit = dialog.getByRole("button", { name: "Read the host key" });
    expect(submit).toBeDisabled();
    await user.type(dialog.getByRole("textbox", { name: "Type fresh-box to confirm" }), "fresh-bo");
    expect(submit).toBeDisabled();
    await user.type(dialog.getByRole("textbox", { name: "Type fresh-box to confirm" }), "x");
    await user.click(submit);
    const stepUp = await screen.findByRole("dialog", { name: "Confirm it is you" });
    expect(stepUp).toHaveTextContent("Prepare a new server: run the platform's baseline and setup as root, then remove the panel's root key");
    await user.type(within(stepUp).getByLabelText("Authenticator code"), "123456");
    await user.click(within(stepUp).getByRole("button", { name: "Confirm" }));
    expect(await dialog.findByText("Reading the server's SSH host key (no login)…")).toBeVisible();
    expect(bodies).toEqual([{ release: "r1", confirm: "fresh-box" }]);
    expect(proofs).toEqual([{ purpose: "deploy.provision", code: "123456" }]);
  });

  it("without a provisioning key shows the host command and does not start", async () => {
    const user = userEvent.setup();
    renderApp("/servers", OWNER, serve(() => ({ ...VIEW, provisioning_key: null, edtech_ops_key: null, from_configured: false })));
    const dialog = await openPrepare(user);
    expect(dialog.getByText("This server has no provisioning key yet.")).toBeVisible();
    expect(dialog.getByText(VIEW.host_commands.provisioning_key)).toBeVisible();
    expect(dialog.getByText(VIEW.host_commands.edtech_ops_key)).toBeVisible();
    expect(dialog.getByText(/REMOTE_PREPARE_FROM/)).toBeVisible();
    await user.type(dialog.getByRole("textbox", { name: "Type fresh-box to confirm" }), "fresh-box");
    expect(dialog.getByRole("button", { name: "Read the host key" })).toBeDisabled();
  });

  it("shows a refusal in the server's words", async () => {
    const user = userEvent.setup();
    renderApp("/servers", OWNER, serve(() => VIEW, (request, url) =>
      url.pathname === "/api/servers/s1/prepare/" && request.method === "POST" ? apiError(409, "no_server_scripts") : undefined));
    const dialog = await openPrepare(user);
    await user.type(dialog.getByRole("textbox", { name: "Type fresh-box to confirm" }), "fresh-box");
    await user.click(dialog.getByRole("button", { name: "Read the host key" }));
    expect(await dialog.findByText("no_server_scripts from the server")).toBeVisible();
  });

  it("shows the presented fingerprint and confirms exactly it once compared", async () => {
    const user = userEvent.setup();
    const sent: unknown[] = [];
    let current: PrepareView = { ...VIEW, prepare: run({ state: "host_key_shown", presented_fingerprint: PIN }) };
    renderApp("/servers", OWNER, serve(() => current, async (request, url) => {
      if (url.pathname === "/api/servers/s1/prepare/p1/confirm-host-key/") {
        sent.push(await request.json());
        current = {
          ...VIEW, server: { ...VIEW.server, ssh_host_key_fingerprint: PIN, host_hold_until: "2026-12-16T11:00:00Z" },
          prepare: run({ state: "confirmed", presented_fingerprint: PIN, confirmed_fingerprint: PIN }),
        };
        return Response.json(current);
      }
      return undefined;
    }));
    const dialog = await openPrepare(user);
    expect(dialog.getByText(PIN)).toBeVisible();
    const confirm = dialog.getByRole("button", { name: "Confirm the fingerprint" });
    expect(confirm).toBeDisabled();
    await user.click(dialog.getByRole("checkbox", { name: /I compared it/ }));
    await user.click(confirm);
    await waitFor(() => expect(sent).toEqual([{ fingerprint: PIN }]));
    // the hold: the setup cannot run before it ends
    expect(await dialog.findByText("The 1-hour hold after pinning the host key is running.")).toBeVisible();
    await user.type(dialog.getByRole("textbox", { name: "Type fresh-box to confirm" }), "fresh-box");
    expect(dialog.getByRole("button", { name: "Run the setup" })).toBeDisabled();
  });

  it("runs the setup after the hold and shows it running", async () => {
    const user = userEvent.setup();
    const sent: unknown[] = [];
    let current: PrepareView = {
      ...VIEW, server: { ...VIEW.server, ssh_host_key_fingerprint: PIN },
      prepare: run({ state: "confirmed", presented_fingerprint: PIN, confirmed_fingerprint: PIN }),
    };
    renderApp("/servers", OWNER, serve(() => current, async (request, url) => {
      if (url.pathname === "/api/servers/s1/prepare/p1/run/") {
        sent.push(await request.json());
        current = { ...current, prepare: run({ state: "running", confirmed_fingerprint: PIN, deadline: "2026-12-16T12:20:00Z" }) };
        return Response.json(current, { status: 202 });
      }
      return undefined;
    }));
    const dialog = await openPrepare(user);
    expect(dialog.getByText("/opt/edtech/client-a")).toBeVisible();
    await user.type(dialog.getByRole("textbox", { name: "Type fresh-box to confirm" }), "fresh-box");
    await user.click(dialog.getByRole("button", { name: "Run the setup" }));
    expect(await dialog.findByText("Running the setup on the server as root…")).toBeVisible();
    expect(dialog.getByText(/Fetch and check the scripts/)).toHaveTextContent("✓");
    expect(dialog.getByText(/Server baseline/)).toHaveTextContent("✓");
    expect(dialog.getByText(/Platform setup/)).toHaveTextContent("→");
    expect(dialog.getByText(/Remove the panel's root key/)).toHaveTextContent("·");
    expect(sent).toEqual([{ confirm: "fresh-box" }]);
  });

  it("ends ok and offers the first deploy", async () => {
    const user = userEvent.setup();
    const done = run({
      state: "ok", root_line_removed: true, exit_status: 0, finished_at: "2026-12-16T12:05:00Z",
      result: { status: "ok", exit_code: 0, changed: 9, floor: "created", release_key: "not_pinned", reason: "" },
      log: "edtech-ops-setup: ok; changed: 9",
    });
    renderApp("/servers", OWNER, serve(() => ({ ...VIEW, provisioning_key: null, prepare: done }), undefined, { ...SERVER, status: "provisioned" }));
    const dialog = await openPrepare(user);
    expect(dialog.getByText("fresh-box is prepared.")).toBeVisible();
    expect(dialog.getByText(/root no longer accepts the panel's key/)).toBeVisible();
    expect(dialog.getByText("ok (exit code 0)")).toBeVisible();
    expect(dialog.getByRole("link", { name: "Open Sample Client's deployments" })).toHaveAttribute("href", "/clients?client=c1&tab=deployments");
    expect(dialog.getByText(/First deploy with features file/)).toBeVisible();
  });

  it("shows a failure in words with its result and log, and runs again", async () => {
    const user = userEvent.setup();
    const failed = run({
      state: "failed", failure_code: "setup_failed", exit_status: 1,
      result: { status: "failed", exit_code: 1, changed: 0, floor: "", release_key: "", reason: "missing docker" },
      log: "edtech-ops-setup: preflight\nmissing docker",
    });
    renderApp("/servers", OWNER, serve(() => ({ ...VIEW, prepare: failed })));
    const dialog = await openPrepare(user);
    expect(dialog.getByText("The prepare failed.")).toBeVisible();
    expect(dialog.getByText(PREPARE_FAILURE_TEXT.setup_failed!)).toBeVisible();
    expect(dialog.getByText("failed (exit code 1)")).toBeVisible();
    expect(dialog.getByText("missing docker", { selector: "dd" })).toBeVisible();
    expect(dialog.getByText(/edtech-ops-setup: preflight/)).toBeVisible();
    expect(dialog.queryByRole("link", { name: /deployments/ })).toBeNull(); // no first deploy after a failure
    await user.click(dialog.getByRole("button", { name: "Run again" }));
    expect(dialog.getByRole("button", { name: "Read the host key" })).toBeVisible();
    await user.click(dialog.getByRole("button", { name: "Back" }));
    expect(dialog.getByText("The prepare failed.")).toBeVisible();
  });

  it("a key root still accepts: no first deploy, and Remove the key again", async () => {
    const user = userEvent.setup();
    const sent: unknown[] = [];
    let current: PrepareView = {
      ...VIEW, prepare: run({ state: "key_left", result: { status: "ok", exit_code: 0, changed: 9, floor: "created", release_key: "", reason: "" } }),
    };
    renderApp("/servers", OWNER, serve(() => current, async (request, url) => {
      if (url.pathname === "/api/servers/s1/prepare/p1/remove-key/") {
        sent.push(await request.json());
        current = { ...current, prepare: run({ state: "closing" }) };
        return Response.json(current, { status: 202 });
      }
      return undefined;
    }, { ...SERVER, status: "provisioned" }));
    const dialog = await openPrepare(user);
    expect(dialog.getByText("The setup worked, but root still accepts the panel's key.")).toBeVisible();
    expect(dialog.queryByRole("link", { name: /deployments/ })).toBeNull();
    await user.type(dialog.getByRole("textbox", { name: "Type fresh-box to confirm" }), "fresh-box");
    await user.click(dialog.getByRole("button", { name: "Remove the key again" }));
    expect(await dialog.findByText("Removing the panel's root key from the server…")).toBeVisible();
    expect(sent).toEqual([{ confirm: "fresh-box" }]);
  });

  it("cancels before the setup", async () => {
    const user = userEvent.setup();
    let cancelled = 0;
    renderApp("/servers", OWNER, serve(() => ({ ...VIEW, prepare: run({ state: "host_key_shown", presented_fingerprint: PIN }) }), (_request, url) => {
      if (url.pathname === "/api/servers/s1/prepare/p1/cancel/") {
        cancelled += 1;
        return Response.json({ ...VIEW, prepare: run({ state: "failed", failure_code: "cancelled" }) });
      }
      return undefined;
    }));
    const dialog = await openPrepare(user);
    await user.click(dialog.getByRole("button", { name: "Cancel the prepare" }));
    await waitFor(() => expect(cancelled).toBe(1));
  });
});

const BASELINE_OK = {
  status: "ok", exit_code: 0, changed: 4, installed: 3, docker: "active", compose: "2.27.1", swap: "created",
  ssh_include: "present", timezone: "Africa/Cairo", reason: "",
};

describe("Prepare server: the server baseline (GAP 4b)", () => {
  it("shows the baseline running before the platform setup", async () => {
    const user = userEvent.setup();
    const at = run({ state: "baseline", confirmed_fingerprint: PIN, deadline: "2026-12-16T12:25:00Z" });
    renderApp("/servers", OWNER, serve(() => ({ ...VIEW, prepare: at })));
    const dialog = await openPrepare(user);
    expect(dialog.getByText(/^Running the server baseline on the server as root/)).toBeVisible();
    expect(dialog.getByText(/Fetch and check the scripts/)).toHaveTextContent("✓");
    expect(dialog.getByText(/Server baseline/)).toHaveTextContent("→");
    expect(dialog.getByText(/Platform setup/)).toHaveTextContent("·");
  });

  it("shows the baseline's summary once it ended ok, while the setup runs", async () => {
    const user = userEvent.setup();
    const at = run({ state: "running", baseline: BASELINE_OK, baseline_exit_status: 0 });
    renderApp("/servers", OWNER, serve(() => ({ ...VIEW, prepare: at })));
    const dialog = await openPrepare(user);
    const summary = within(dialog.getByRole("region", { name: "Server baseline" }));
    expect(summary.getByText("ok (exit code 0)")).toBeVisible();
    expect(summary.getByText("Packages installed").nextElementSibling).toHaveTextContent("3");
    expect(summary.getByText("2.27.1")).toBeVisible();
    expect(summary.getByText("created")).toBeVisible();
  });

  it("keeps the baseline's summary next to the setup's when the prepare is done", async () => {
    const user = userEvent.setup();
    const done = run({
      state: "ok", root_line_removed: true, exit_status: 0, baseline: BASELINE_OK, baseline_exit_status: 0,
      result: { status: "ok", exit_code: 0, changed: 9, floor: "created", release_key: "", reason: "" },
    });
    renderApp("/servers", OWNER, serve(() => ({ ...VIEW, provisioning_key: null, prepare: done }), undefined, { ...SERVER, status: "provisioned" }));
    const dialog = await openPrepare(user);
    expect(dialog.getByText("fresh-box is prepared.")).toBeVisible();
    expect(dialog.getByRole("region", { name: "Server baseline" })).toHaveTextContent("Africa/Cairo");
    expect(dialog.getByRole("region", { name: "Platform setup" })).toHaveTextContent("ok (exit code 0)");
  });

  it("a failed baseline shows its reason and log, no setup result, and runs again", async () => {
    const user = userEvent.setup();
    const reason = "another server-baseline run is in progress";
    const failed = run({
      state: "failed", failure_code: "baseline_failed", baseline_exit_status: 1,
      baseline: { ...BASELINE_OK, status: "failed", exit_code: 1, changed: 0, installed: 0, docker: "", compose: "", swap: "", reason },
      baseline_log: "server-baseline: lock held",
    });
    renderApp("/servers", OWNER, serve(() => ({ ...VIEW, prepare: failed })));
    const dialog = await openPrepare(user);
    expect(dialog.getByText("The prepare failed.")).toBeVisible();
    expect(dialog.getByText(PREPARE_FAILURE_TEXT.baseline_failed!)).toBeVisible();
    expect(dialog.getByText(reason, { selector: "dd" })).toBeVisible();
    expect(dialog.getByText("failed (exit code 1)")).toBeVisible();
    expect(dialog.getByRole("region", { name: "Server baseline log (the end, secrets removed)" })).toHaveTextContent("lock held");
    expect(dialog.queryByRole("region", { name: "Platform setup" })).toBeNull();
    expect(dialog.queryByRole("link", { name: /deployments/ })).toBeNull();
    await user.click(dialog.getByRole("button", { name: "Run again" }));
    expect(dialog.getByRole("button", { name: "Read the host key" })).toBeVisible();
  });

  it("a garbled baseline line: the code in words, nothing invented", async () => {
    const user = userEvent.setup();
    const failed = run({ state: "failed", failure_code: "baseline_no_result", baseline_exit_status: 0, baseline_log: "{not json" });
    renderApp("/servers", OWNER, serve(() => ({ ...VIEW, prepare: failed })));
    const dialog = await openPrepare(user);
    expect(dialog.getByText(PREPARE_FAILURE_TEXT.baseline_no_result!)).toBeVisible();
    expect(dialog.queryByRole("region", { name: "Server baseline" })).toBeNull();
    expect(dialog.queryByRole("region", { name: "Platform setup" })).toBeNull();
  });

  it("an older release is not offered, and says why", async () => {
    const user = userEvent.setup();
    const view = { ...VIEW, releases: [], refused_releases: [{ tag: "v1.2.9", code: "baseline_missing" }] };
    renderApp("/servers", OWNER, serve(() => view));
    const dialog = await openPrepare(user);
    const list = within(dialog.getByRole("list", { name: "Releases not offered" }));
    expect(list.getByRole("listitem")).toHaveTextContent("v1.2.9: This release has no server-baseline.sh. Prepare needs v1.3.0 or later.");
    expect(dialog.getByText(/No verified release has the server baseline/)).toBeVisible();
    await user.type(dialog.getByRole("textbox", { name: "Type fresh-box to confirm" }), "fresh-box");
    expect(dialog.getByRole("button", { name: "Read the host key" })).toBeDisabled();
  });
});

const FAILED_SETUP = run({
  state: "failed", failure_code: "setup_failed", exit_status: 1, confirmed_fingerprint: PIN, finished_at: "2026-12-16T09:30:00Z",
  result: { status: "failed", exit_code: 1, changed: 0, floor: "", release_key: "", reason: "missing docker" },
  log: "edtech-ops-setup: preflight\nmissing docker",
  abandon: { refusal: "", auto_at: new Date(Date.now() + 6 * 3_600_000).toISOString() },  // ahead of the test's clock
});

describe("Prepare server: abandon a failed prepare (FINDING-11)", () => {
  it("abandons with the server's name and a fresh code, then shows the key's removal", async () => {
    const user = userEvent.setup();
    const bodies: unknown[] = [];
    const proofs: unknown[] = [];
    let proven = false;
    let current: PrepareView = { ...VIEW, server: { ...VIEW.server, ssh_host_key_fingerprint: PIN }, prepare: FAILED_SETUP };
    renderApp("/servers", OWNER, serve(() => current, async (request, url) => {
      if (url.pathname === "/api/auth/step-up/") {
        proofs.push(await request.json());
        proven = true;
        return new Response(null, { status: 204 });
      }
      if (url.pathname === "/api/servers/s1/prepare/p1/abandon/") {
        if (!proven) return apiError(403, "step_up_required", { purpose: "deploy.provision" });
        bodies.push(await request.json());
        current = { ...current, prepare: run({ ...FAILED_SETUP, state: "closing", abandoned_at: "2026-12-16T10:00:00Z", abandon: { refusal: "wrong_state", auto_at: null } }) };
        return Response.json(current, { status: 202 });
      }
      return undefined;
    }));
    const dialog = await openPrepare(user);
    expect(dialog.getByText("The prepare failed.")).toBeVisible();
    expect(dialog.getByText(/If nobody runs it again, the panel abandons it by itself at/)).toBeVisible();
    expect(dialog.getByRole("button", { name: "Run again" })).toBeEnabled();
    await user.click(dialog.getByRole("button", { name: "Abandon this prepare" }));
    const form = within(dialog.getByRole("form", { name: "Abandon this prepare" }));
    expect(form.getByText(/checks that root refuses the key, and only then destroys/)).toBeVisible();
    expect(form.getByText(/Every Owner is told/)).toBeVisible();
    const submit = form.getByRole("button", { name: "Abandon this prepare" });
    expect(submit).toBeDisabled();
    await user.type(form.getByRole("textbox", { name: "Type fresh-box to confirm" }), "fresh-box");
    await user.click(submit);
    const stepUp = await screen.findByRole("dialog", { name: "Confirm it is you" });
    await user.type(within(stepUp).getByLabelText("Authenticator code"), "123456");
    await user.click(within(stepUp).getByRole("button", { name: "Confirm" }));
    expect(await dialog.findByText("Removing the panel's root key from the server…")).toBeVisible();
    expect(dialog.getByText(/This failed prepare is being abandoned/)).toBeVisible();
    expect(dialog.queryByText(/Platform setup/)).toBeNull(); // no steps: only the key's removal runs
    expect(bodies).toEqual([{ confirm: "fresh-box" }]);
    expect(proofs).toEqual([{ purpose: "deploy.provision", code: "123456" }]);
  });

  it("Back returns to the failure without sending anything", async () => {
    const user = userEvent.setup();
    let posts = 0;
    renderApp("/servers", OWNER, serve(() => ({ ...VIEW, prepare: FAILED_SETUP }), (request) => {
      if (request.method === "POST") posts += 1;
      return undefined;
    }));
    const dialog = await openPrepare(user);
    await user.click(dialog.getByRole("button", { name: "Abandon this prepare" }));
    await user.click(dialog.getByRole("button", { name: "Back" }));
    expect(dialog.getByText("The prepare failed.")).toBeVisible();
    expect(posts).toBe(0);
  });

  it("a refusal the Owner can wait out keeps the button off and says why", async () => {
    const user = userEvent.setup();
    const held = { ...FAILED_SETUP, abandon: { refusal: "host_hold", auto_at: FAILED_SETUP.abandon.auto_at } };
    renderApp("/servers", OWNER, serve(() => ({ ...VIEW, prepare: held })));
    const dialog = await openPrepare(user);
    expect(dialog.getByRole("button", { name: "Abandon this prepare" })).toBeDisabled();
    expect(dialog.getByText("The 1-hour hold after pinning the host key is still running.")).toBeVisible();
  });

  it("is not offered once the key is destroyed", async () => {
    const user = userEvent.setup();
    const prepare = { ...FAILED_SETUP, abandon: { refusal: "no_provisioning_key", auto_at: null } };
    renderApp("/servers", OWNER, serve(() => ({ ...VIEW, provisioning_key: null, prepare })));
    const dialog = await openPrepare(user);
    expect(dialog.queryByRole("button", { name: "Abandon this prepare" })).toBeNull();
    expect(dialog.getByRole("button", { name: "Run again" })).toBeVisible();
    expect(abandonRefusalText("host_key_changed")).toMatch(/^The server's host key/);
    expect(abandonRefusalText("constructor")).toBe("It cannot be abandoned now.");
  });

  it("rewords the time the panel abandons it by itself once that time has passed (review m5)", async () => {
    const user = userEvent.setup();
    const late = { ...FAILED_SETUP, abandon: { refusal: "", auto_at: new Date(Date.now() - 60_000).toISOString() } };
    renderApp("/servers", OWNER, serve(() => ({ ...VIEW, prepare: late })));
    const dialog = await openPrepare(user);
    expect(dialog.queryByText(/^If nobody runs it again/)).toBeNull();
    expect(dialog.getByText(/^The panel was due to abandon it by itself at .* It does so at its next check, unless a reason shows here\.$/)).toBeVisible();
  });

  it("a newer provisioning key is the next attempt's: no button, a plain sentence, and Run again (review M1)", async () => {
    const user = userEvent.setup();
    const prepare = { ...FAILED_SETUP, abandon: { refusal: "key_replaced", auto_at: null } };
    renderApp("/servers", OWNER, serve(() => ({ ...VIEW, prepare })));
    const dialog = await openPrepare(user);
    expect(dialog.queryByRole("button", { name: "Abandon this prepare" })).toBeNull();
    expect(dialog.queryByText(/may still be in root/)).toBeNull();
    expect(dialog.getByText(/^This prepare's provisioning key is already destroyed, .* Run again uses it\.$/)).toBeVisible();
    expect(dialog.getByRole("button", { name: "Run again" })).toBeVisible();
  });

  it("shows an abandoned prepare, and Prepare again starts a new one", async () => {
    const user = userEvent.setup();
    const done = run({
      ...FAILED_SETUP, state: "abandoned", root_line_removed: true, abandoned_at: "2026-12-16T10:00:00Z",
      abandoned_automatically: true, abandon: { refusal: "wrong_state", auto_at: null },
    });
    renderApp("/servers", OWNER, serve(() => ({ ...VIEW, provisioning_key: null, prepare: done })));
    const dialog = await openPrepare(user);
    expect(dialog.getByText("This prepare was abandoned.")).toBeVisible();
    expect(dialog.getByText(/Root no longer accepts the panel's provisioning key, and the key is destroyed\./)).toBeVisible();
    expect(dialog.getByText(/The panel did it by itself/)).toBeVisible();
    expect(dialog.getByText("fresh-box is not prepared.")).toBeVisible();
    expect(dialog.queryByRole("link", { name: /deployments/ })).toBeNull();
    await user.click(dialog.getByRole("button", { name: "Prepare again" }));
    expect(dialog.getByText("This server has no provisioning key yet.")).toBeVisible();
  });

  it("an abandon whose key root still accepts says so, with Remove the key again", async () => {
    const user = userEvent.setup();
    const left = run({ ...FAILED_SETUP, state: "key_left", abandoned_at: "2026-12-16T10:00:00Z", abandon: { refusal: "wrong_state", auto_at: null } });
    renderApp("/servers", OWNER, serve(() => ({ ...VIEW, prepare: left })));
    const dialog = await openPrepare(user);
    expect(dialog.getByText("The prepare was abandoned, but root still accepts the panel's key.")).toBeVisible();
    expect(dialog.queryByRole("region", { name: "Platform setup" })).toBeNull();
    expect(dialog.getByRole("button", { name: "Remove the key again" })).toBeVisible();
  });
});

describe("prepare failure codes in plain words", () => {
  const PROVISIONING = readFrontendFile("../backend/deployments/provisioning.py");

  function failureCodes(): string[] {
    const block = /^FAILURE_CODES = \(([\s\S]*?)^\)/m.exec(PROVISIONING)?.[1] ?? "";
    return [...block.matchAll(/"([a-z0-9_]+)"/g)].map((match) => match[1]!);
  }

  it("reads the backend's list (the scan bites)", () => {
    expect(failureCodes()).toEqual(expect.arrayContaining(["timeout", "no_result_line", "setup_failed", "script_sha256_mismatch"]));
    expect(failureCodes().length).toBeGreaterThan(30);
  });

  it("covers every failure code, in words, never the code", () => {
    expect(failureCodes().filter((code) => !Object.hasOwn(PREPARE_FAILURE_TEXT, code))).toEqual([]);
    for (const [code, text] of Object.entries(PREPARE_FAILURE_TEXT)) {
      expect(text).not.toContain(code);
      expect(text).toMatch(/^[A-Z].*\.$/);
    }
    expect(prepareFailureText("constructor")).toBe("It failed.");
  });
});
