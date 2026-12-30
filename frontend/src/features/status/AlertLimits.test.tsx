import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { apiError, meWith } from "@/test/api";
import { renderApp } from "@/test/renderApp";

import { serverStatus } from "@/test/fixtures/status";

import type { LimitRule, ServerLimits } from "./limitsApi";

const SERVER = {
  id: "s1", label: "web-1", provider: "Provider X", provider_ref: "vm-1", plan: "small", region: "eu", address: "198.51.100.7",
  os: "Debian 13", vcpu: 4, ram_mb: 4096, disk_gb: 80, status: "ready", renewal_date: null, ssh_host_key_fingerprint: "",
  notes: "", client: null, client_name: null, installed_release: null, installed_release_tag: null, installed_recorded_at: null,
  installed_attention: null, maintenance: null, archived_at: null, version: 5,
  created_at: "2026-01-01T00:00:00Z", updated_at: "2026-01-01T00:00:00Z",
};
const CPU: LimitRule = {
  key: "cpu", label: "CPU", unit: "%", lower_is_worse: false, editable: true,
  default: { warning: 80, critical: 95, sustained: 300 }, fleet: null, override: null,
  effective: { warning: 80, critical: 95, sustained: 300 }, override_version: 3,
  bounds: { warning: [50, 95], critical: [70, 100], sustained: [60, 3600] },
};
const PORT: LimitRule = {
  ...CPU, key: "public_port", label: "Unexpected public port", unit: "count", editable: false,
  default: { warning: null, critical: 1, sustained: 0 }, effective: { warning: null, critical: 1, sustained: 0 },
  bounds: { warning: null, critical: null, sustained: null },
};
const LIMITS: ServerLimits = {
  results: [CPU, PORT],
  states: { cpu: { level: "warning", value: 88, muted: true } },
  drift: { vcpu: { entered: 4, reported: 8 } },
};

function serve(overrides: (request: Request, url: URL) => Response | undefined | Promise<Response | undefined> = () => undefined) {
  return async (request: Request, url: URL) => {
    const answer = await overrides(request, url);
    if (answer) return answer;
    if (url.pathname === "/api/servers/s1/status/") return Response.json(serverStatus());
    if (url.pathname === "/api/servers/s1/limits/" && request.method === "GET") return Response.json(LIMITS);
    return undefined;
  };
}

const STATUS = "/fleet/servers/s1/status";

/** The limits moved from the server sheet to the status page's last tab (observability O4). */
async function openLimits(user: ReturnType<typeof userEvent.setup>) {
  await user.click(await screen.findByRole("tab", { name: "Alert limits" }));
  return within(await screen.findByRole("tabpanel", { name: "Alert limits" }));
}

describe("Alert limits", () => {
  it("is no longer in the server sheet, which links to the status page instead", async () => {
    const user = userEvent.setup();
    renderApp("/servers", meWith("servers.view", "monitoring.limits"), async (_request, url) => {
      if (url.pathname === "/api/servers/") return Response.json({ count: 1, next: null, previous: null, results: [SERVER] });
      if (url.pathname === "/api/servers/s1/") return Response.json(SERVER);
      if (url.pathname === "/api/servers/s1/report-tokens/") return Response.json({ results: [] });
      if (url.pathname === "/api/clients/choices/") return Response.json({ results: [], truncated: false });
      return undefined;
    });
    await user.click(await screen.findByRole("button", { name: "web-1" }));
    const sheet = within(await screen.findByRole("dialog", { name: "web-1" }));
    expect(await sheet.findByRole("link", { name: /Open the system status/ })).toHaveAttribute("href", "/fleet/servers/s1/status");
    expect(sheet.queryByRole("table", { name: "Alert limits" })).toBeNull();
  });

  it("shows the limits, the muted level and the drift to a reader, with no change buttons", async () => {
    const user = userEvent.setup();
    renderApp(STATUS, meWith("servers.view"), serve());
    const panel = await openLimits(user);
    const table = within(await panel.findByRole("table", { name: "Alert limits" }));
    expect(table.getByText("warning (muted)")).toBeInTheDocument();
    expect(panel.getByLabelText("Inventory drift")).toHaveTextContent("vCPU 4 recorded, 8 reported");
    expect(panel.queryByRole("button", { name: "Change CPU" })).toBeNull();
  });

  it("saves an override for this server on its kept version, and never offers fixed rules", async () => {
    const user = userEvent.setup();
    const sent: { path: string; body: unknown }[] = [];
    renderApp(STATUS, meWith("servers.view", "monitoring.limits"), serve(async (request, url) => {
      if (request.method === "POST") {
        sent.push({ path: url.pathname, body: await request.json() });
        return Response.json(LIMITS);
      }
      return undefined;
    }));
    const panel = await openLimits(user);
    expect(await panel.findByRole("button", { name: "Change CPU" })).toBeInTheDocument();
    expect(panel.queryByRole("button", { name: "Change Unexpected public port" })).toBeNull();
    await user.click(panel.getByRole("button", { name: "Change CPU" }));
    const dialog = within(await screen.findByRole("dialog", { name: "CPU limits" }));
    const warning = dialog.getByRole("textbox", { name: /Warning/ });
    await user.clear(warning);
    await user.type(warning, "70");
    await user.click(dialog.getByRole("button", { name: "Save for this server" }));
    await waitFor(() => expect(sent).toHaveLength(1));
    expect(sent[0]).toEqual({ path: "/api/servers/s1/limits/cpu/", body: { warning: 70, critical: 95, sustained: 300, version: 3 } });
  });

  it("shows the server's refusal of a value outside the bounds", async () => {
    const user = userEvent.setup();
    renderApp(STATUS, meWith("servers.view", "monitoring.limits"), serve((request, url) =>
      request.method === "POST" && url.pathname.endsWith("/cpu/") ? apiError(400, "out_of_bounds") : undefined));
    const panel = await openLimits(user);
    await user.click(await panel.findByRole("button", { name: "Change CPU" }));
    const dialog = within(await screen.findByRole("dialog", { name: "CPU limits" }));
    await user.click(dialog.getByRole("button", { name: "Save for every server" }));
    expect(await dialog.findByText("That value is outside the rule's allowed range.")).toBeInTheDocument();
  });

  it("after a colleague's change: says what is saved now, keeps the edit, and the next save goes on the new version", async () => {
    const user = userEvent.setup();
    const sent: { version: number; warning: number }[] = [];
    let saved = CPU;
    renderApp(STATUS, meWith("servers.view", "monitoring.limits"), serve(async (request, url) => {
      if (request.method === "GET" && url.pathname === "/api/servers/s1/limits/") return Response.json({ ...LIMITS, results: [saved, PORT] });
      if (request.method !== "POST") return undefined;
      const body = await request.json() as { version: number; warning: number };
      sent.push(body);
      if (body.version !== 4) {
        saved = { ...CPU, override_version: 4, effective: { warning: 60, critical: 90, sustained: 120 } };
        return apiError(409, "stale_version");
      }
      return Response.json(LIMITS);
    }));
    const panel = await openLimits(user);
    await user.click(await panel.findByRole("button", { name: "Change CPU" }));
    const dialog = within(await screen.findByRole("dialog", { name: "CPU limits" }));
    const warning = dialog.getByRole("textbox", { name: /Warning/ });
    await user.clear(warning);
    await user.type(warning, "٧٠");
    await user.click(dialog.getByRole("button", { name: "Save for this server" }));
    expect(await dialog.findByText("Saved now: warning 60 %, critical 90 %, for 120 s.")).toBeVisible();
    expect(warning).toHaveValue("70");
    await user.click(dialog.getByRole("button", { name: "Save for this server" }));
    await waitFor(() => expect(sent.map((one) => [one.version, one.warning])).toEqual([[3, 70], [4, 70]]));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "CPU limits" })).toBeNull());
  });
});
