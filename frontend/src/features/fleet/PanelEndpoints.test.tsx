import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { apiError, meWith, page } from "@/test/api";
import { readFrontendFile } from "@/test/files";
import { renderApp } from "@/test/renderApp";

import { ENDPOINTS_FAILURE_TEXT, endpointsFailureText } from "./endpointsCodes";
import type { EndpointsJob, EndpointsView } from "./endpointsApi";
import type { Server } from "./fleetApi";

const OWNER = { ...meWith("servers.view", "servers.manage"), roles: [{ id: "r0", name: "Owner", is_system: true }] };
const REGISTRY = "registry.cp.example.com/edtech";
const HOOKS = "https://hooks.cp.example.com";
const OLD_REGISTRY = "registry.old-panel.example.net/edtech";

const SERVER: Server = {
  id: "s1", label: "box-one", provider: "Provider X", provider_ref: "", plan: "small", region: "eu", address: "198.51.100.7",
  os: "Ubuntu 24.04 LTS", vcpu: 2, ram_mb: 4096, disk_gb: 80, status: "ready", renewal_date: null,
  ssh_host_key_fingerprint: "SHA256:" + "P".repeat(43), notes: "", client: "c1", client_name: "Sample Client",
  installed_release: null, installed_release_tag: null, installed_recorded_at: null, installed_attention: null,
  maintenance: null, archived_at: null, version: 3, created_at: "2026-01-01T00:00:00Z", updated_at: "2026-01-01T00:00:00Z",
};

const VIEW: EndpointsView = {
  server: { id: "s1", label: "box-one", status: "ready" },
  client: { id: "c1", name: "Sample Client", slug: "client-a" },
  panel: { registry_host: REGISTRY, hooks_base_url: HOOKS, problem: "" },
  current: null,
  mismatch: [],
  latest: null,
  confirm: { server: "box-one", client: "client-a", all: "all servers" },
  upgrade_from: "v1.3.0",
};

function job(overrides: Partial<EndpointsJob>): EndpointsJob {
  return {
    id: "j1", action: "show", state: "done", failure_code: "", batch: null, registry_host: "", hooks_base_url: "",
    created_at: "2026-12-16T09:00:00Z", finished_at: "2026-12-16T09:00:05Z", exit_status: 0, result: null, ...overrides,
  };
}

const MISMATCH: EndpointsView = {
  ...VIEW,
  current: {
    registry_host: OLD_REGISTRY, hooks_base_url: null, report_url: null, monthly_url: null, seen_at: "2026-12-16T09:00:05Z",
  },
  mismatch: ["registry_host", "hooks_base_url"],
  latest: job({}),
};

type Handler = (request: Request, url: URL) => Response | undefined | Promise<Response | undefined>;

function serve(view: () => EndpointsView, extra: Handler = () => undefined, server: Server = SERVER): Handler {
  return async (request, url) => {
    const answer = await extra(request, url);
    if (answer) return answer;
    if (url.pathname === "/api/servers/" && request.method === "GET") return Response.json(page([server]));
    if (url.pathname === "/api/servers/s1/" && request.method === "GET") return Response.json(server);
    if (url.pathname === "/api/clients/choices/") return Response.json({ results: [], truncated: false });
    if (url.pathname === "/api/servers/s1/endpoints/" && request.method === "GET") return Response.json(view());
    return undefined;
  };
}

async function openSheet() {
  const sheet = within(await screen.findByRole("dialog", { name: "box-one" }));
  await sheet.findByRole("heading", { name: "Panel endpoints" });
  await sheet.findByRole("button", { name: "Check now" });
  return sheet;
}

describe("Panel endpoints", () => {
  it("is shown to an Owner only", async () => {
    renderApp("/servers?server=s1", meWith("servers.view", "servers.manage", "servers.set_host_key"), serve(() => VIEW));
    const sheet = within(await screen.findByRole("dialog", { name: "box-one" }));
    await sheet.findByText("Address and SSH host key");
    expect(sheet.queryByRole("heading", { name: "Panel endpoints" })).toBeNull();
  });

  it("is not shown for a server that is not in service", async () => {
    renderApp("/servers?server=s1", OWNER, serve(() => VIEW, undefined, { ...SERVER, status: "planned" }));
    const sheet = within(await screen.findByRole("dialog", { name: "box-one" }));
    await sheet.findByText("Address and SSH host key");
    expect(sheet.queryByRole("heading", { name: "Panel endpoints" })).toBeNull();
  });

  it("warns when the server points at another panel, and a never-set report address counts", async () => {
    renderApp("/servers?server=s1", OWNER, serve(() => MISMATCH));
    const sheet = await openSheet();
    expect(sheet.getByText("This server does not point at this panel.")).toBeVisible();
    expect(sheet.getByText(/reporting agent's address was never set/)).toBeVisible();
    expect(sheet.getByText(OLD_REGISTRY)).toBeVisible();
    expect(sheet.getByText("never set")).toBeVisible();
    expect(sheet.getByText(REGISTRY)).toBeVisible();
    expect(sheet.getAllByText("differs")).toHaveLength(2);
  });

  it("shows no warning before the server was read, and Check now reads it", async () => {
    const user = userEvent.setup();
    const posts: string[] = [];
    let current = VIEW;
    renderApp("/servers?server=s1", OWNER, serve(() => current, async (request, url) => {
      if (url.pathname === "/api/servers/s1/endpoints/show/" && request.method === "POST") {
        posts.push(url.pathname);
        current = { ...VIEW, latest: job({ state: "queued", finished_at: null, exit_status: null }) };
        return Response.json(current, { status: 202 });
      }
      return undefined;
    }));
    const sheet = await openSheet();
    expect(sheet.queryByText("This server does not point at this panel.")).toBeNull();
    expect(sheet.getAllByText("not read yet")).toHaveLength(2);
    await user.click(sheet.getByRole("button", { name: "Check now" }));
    expect(await sheet.findByText("Reading the server's panel endpoints…")).toBeVisible();
    expect(posts).toEqual(["/api/servers/s1/endpoints/show/"]);
    expect(sheet.getByRole("button", { name: "Update panel endpoints" })).toBeDisabled();
  });

  it("updates with the panel's own values after the typed confirmation and a fresh code", async () => {
    const user = userEvent.setup();
    const bodies: unknown[] = [];
    const proofs: unknown[] = [];
    let proven = false;
    let current = MISMATCH;
    renderApp("/servers?server=s1", OWNER, serve(() => current, async (request, url) => {
      if (url.pathname === "/api/auth/step-up/") {
        proofs.push(await request.json());
        proven = true;
        return new Response(null, { status: 204 });
      }
      if (url.pathname === "/api/servers/s1/endpoints/set/" && request.method === "POST") {
        if (!proven) return apiError(403, "step_up_required", { purpose: "servers.endpoints" });
        bodies.push(await request.json());
        current = { ...MISMATCH, latest: job({ action: "set", state: "queued", finished_at: null }) };
        return Response.json({ ...current, queued: [{ server: { id: "s1", label: "box-one" }, job: "j2" }], skipped: [] }, { status: 202 });
      }
      return undefined;
    }));
    const sheet = await openSheet();
    await user.click(sheet.getByRole("button", { name: "Update panel endpoints" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Update panel endpoints" }));
    expect(dialog.getByText(REGISTRY)).toBeVisible();
    expect(dialog.getByText(HOOKS)).toBeVisible();
    expect(dialog.queryAllByRole("textbox")).toHaveLength(1); // only the confirmation: no value can be typed
    const submit = dialog.getByRole("button", { name: "Update panel endpoints" });
    expect(submit).toBeDisabled();
    await user.type(dialog.getByRole("textbox", { name: "Type box-one to confirm" }), "box-one");
    await user.click(submit);
    const stepUp = await screen.findByRole("dialog", { name: "Confirm it is you" });
    expect(stepUp).toHaveTextContent("Point servers at this panel: update their registry host and report addresses");
    await user.type(within(stepUp).getByLabelText("Authenticator code"), "123456");
    await user.click(within(stepUp).getByRole("button", { name: "Confirm" }));
    expect(await dialog.findByText("1 server is being updated.")).toBeVisible();
    expect(bodies).toEqual([{ scope: "server", confirm: "box-one" }]);
    expect(proofs).toEqual([{ purpose: "servers.endpoints", code: "123456" }]);
  });

  it("asks for the client's slug for a batch and lists the servers skipped", async () => {
    const user = userEvent.setup();
    const bodies: unknown[] = [];
    renderApp("/servers?server=s1", OWNER, serve(() => MISMATCH, async (request, url) => {
      if (url.pathname === "/api/servers/s1/endpoints/set/" && request.method === "POST") {
        bodies.push(await request.json());
        return Response.json({
          ...MISMATCH,
          queued: [{ server: { id: "s1", label: "box-one" }, job: "j2" }, { server: { id: "s2", label: "box-two" }, job: "j3" }],
          skipped: [{ server: { id: "s3", label: "box-three" }, code: "server_busy", message: "Another job of this server is under way." }],
        }, { status: 202 });
      }
      return undefined;
    }));
    const sheet = await openSheet();
    await user.click(sheet.getByRole("button", { name: "Update panel endpoints" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Update panel endpoints" }));
    await user.click(dialog.getByRole("combobox", { name: "Which servers" }));
    await user.click(await screen.findByRole("option", { name: "Every server of this client" }));
    await user.type(dialog.getByRole("textbox", { name: "Type client-a to confirm" }), "client-a");
    await user.click(dialog.getByRole("button", { name: "Update panel endpoints" }));
    expect(await dialog.findByText("2 servers are being updated.")).toBeVisible();
    expect(dialog.getByText(/Another job of this server is under way/)).toBeVisible();
    expect(bodies).toEqual([{ scope: "client", confirm: "client-a" }]);
  });

  it("names the release to re-run the setup from when the server's scripts are too old", async () => {
    const old = { ...VIEW, latest: job({ state: "failed", failure_code: "scripts_too_old", exit_status: 126 }) };
    renderApp("/servers?server=s1", OWNER, serve(() => old));
    const sheet = await openSheet();
    expect(sheet.getByText("Reading the server failed.")).toBeVisible();
    expect(sheet.getByText("This server's ops scripts are too old for this. Re-run the setup from release v1.3.0 first.")).toBeVisible();
  });

  it("shows a finished update and its agent restart", async () => {
    const done = {
      ...VIEW, current: { ...MISMATCH.current!, registry_host: REGISTRY, hooks_base_url: HOOKS }, mismatch: [],
      latest: job({ action: "set", result: { status: "updated", exit_code: 0, retagged: 3, untagged: 3, agent: "restarted", backup: "" } }),
    } satisfies EndpointsView;
    renderApp("/servers?server=s1", OWNER, serve(() => done));
    const sheet = await openSheet();
    expect(sheet.getByText("The server now points at this panel.")).toBeVisible();
    expect(sheet.getByText(/3 image tags moved to the new registry host. Reporting agent: restarted./)).toBeVisible();
    expect(sheet.queryByText("This server does not point at this panel.")).toBeNull();
  });

  it("keeps Update off while the panel's own values are not set", async () => {
    renderApp("/servers?server=s1", OWNER, serve(() => ({ ...VIEW, panel: { registry_host: "", hooks_base_url: "", problem: "not_configured" } })));
    const sheet = await openSheet();
    await waitFor(() => expect(sheet.getByRole("button", { name: "Update panel endpoints" })).toBeDisabled());
    expect(sheet.getByText(ENDPOINTS_FAILURE_TEXT.not_configured!)).toBeVisible();
  });
});

describe("panel endpoints failure codes in plain words", () => {
  const ENDPOINTS = readFrontendFile("../backend/deployments/endpoints.py");

  function failureCodes(): string[] {
    const block = /^FAILURE_CODES = \(([\s\S]*?)^\)/m.exec(ENDPOINTS)?.[1] ?? "";
    return [...block.matchAll(/"([a-z0-9_]+)"/g)].map((match) => match[1]!);
  }

  it("reads the backend's list (the scan bites)", () => {
    expect(failureCodes()).toEqual(expect.arrayContaining(["scripts_too_old", "agent_restart_failed", "registry_missing_images"]));
    expect(failureCodes().length).toBeGreaterThan(30);
  });

  it("covers every failure code, in words, never the code", () => {
    expect(failureCodes().filter((code) => !Object.hasOwn(ENDPOINTS_FAILURE_TEXT, code))).toEqual([]);
    for (const [code, text] of Object.entries(ENDPOINTS_FAILURE_TEXT)) {
      expect(text).not.toContain(code);
    }
    expect(endpointsFailureText("nope", "v1.3.0")).toBe("It failed.");
  });
});

describe("the server panel in Arabic", () => {
  it("has no English sentence left of its own, and says a refusal that names a release by its code", async () => {
    const user = userEvent.setup();
    const view = {
      ...VIEW, mismatch: ["registry_host", "hooks_base_url"], current: { registry_host: OLD_REGISTRY, hooks_base_url: null, report_url: null, monthly_url: null, seen_at: "2026-12-01T08:00:00Z" },
      latest: job({ state: "failed", failure_code: "scripts_too_old", finished_at: "2026-12-01T08:00:00Z" }),
    };
    const answers: Record<string, unknown> = {
      "/api/servers/": page([SERVER]), "/api/servers/s1/": SERVER, "/api/clients/choices/": { results: [], truncated: false }, "/api/servers/s1/endpoints/": view,
      "/api/servers/s1/report-tokens/": { results: [{ key_id: "AbCdEf123456", created_at: "2026-01-02T00:00:00Z", last_used_at: null, revoked_at: null, ended: "", replaces: null }] },
      "/api/finance/report-keys/": { results: [{ id: "k1", fingerprint: "SHA256:" + "K".repeat(43), state: "pending", trusted_via: "", first_seen_at: "2026-01-02T00:00:00Z", trusted_at: null, revoked_at: null }] },
    };
    let asked = 0;
    renderApp("/servers?server=s1", { ...meWith("servers.view", "servers.manage", "servers.secrets", "clients.view"), roles: OWNER.roles, language: "ar" }, async (request, url) => {
      if (url.pathname.endsWith("/endpoints/show/") && request.method === "POST" && ++asked > 1)
        return apiError(409, "no_server_to_update", { message: "No server can be updated. Refused by the pre-checks: host hold." });
      if (url.pathname.endsWith("/endpoints/show/") && request.method === "POST")
        return apiError(409, "registry_missing_images", { message: "The panel's registry does not hold every image of v1.4.0, which this server runs." });
      return url.pathname in answers ? Response.json(answers[url.pathname]) : undefined;
    });
    const element = await screen.findByRole("dialog", { name: "box-one" });
    const sheet = within(element);
    await user.click(await sheet.findByRole("button", { name: "افحص دلوقتي" }));
    expect(await sheet.findByText("مخزن البانل ناقصه نسخ من الإصدار اللي السيرفر شغّال عليه.")).toBeVisible();
    await user.click(sheet.getByRole("button", { name: "افحص دلوقتي" }));
    expect((await sheet.findByText(/^مفيش سيرفر ينفع يتحدّث\. ./)).textContent).not.toMatch(/[A-Za-z]{3,}/);
    await sheet.findByText("AbCdEf123456");
    await sheet.findByText("مستني حد يقارن البصمة");
    // two or more English words in a row: a sentence, not a name, a tag or an address
    const english = [...element.querySelectorAll("p, h3, dt, dd, li, button, a, label")].map((part) => part.textContent ?? "").filter((text) => /[A-Za-z']{2,} [A-Za-z']{2,} [A-Za-z']{2,}/.test(text));
    expect(english).toEqual([]);
  });
});
