import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { meWith, page } from "@/test/api";
import { renderApp } from "@/test/renderApp";

import type { Server } from "./fleetApi";
import type { ReportKey } from "./reportKeysApi";

const READY: Server = {
  id: "s1", label: "web-1", provider: "Provider X", provider_ref: "vm-1", plan: "small", region: "eu", address: "198.51.100.7",
  os: "Debian 13", vcpu: 2, ram_mb: 4096, disk_gb: 80, status: "ready", renewal_date: null, ssh_host_key_fingerprint: "",
  notes: "", client: null, client_name: null, installed_release: null, installed_release_tag: null, installed_recorded_at: null,
  installed_attention: null, maintenance: null, archived_at: null, version: 5,
  created_at: "2026-01-01T00:00:00Z", updated_at: "2026-01-01T00:00:00Z",
};
// made-up fingerprints in the public form, built at run time
const FP_A = `sha256:${"a1".repeat(32)}`;
const FP_B = `sha256:${"b2".repeat(32)}`;
const KEY: ReportKey = {
  id: "k1", server: "s1", fingerprint: FP_A, state: "trusted", first_seen_at: "2026-01-02T00:00:00Z",
  trusted_at: "2026-01-02T00:00:00Z", trusted_via: "prepare", retired_at: null, revoked_at: null, version: 1,
};

function serve(keys: ReportKey[], seen: string[] = []) {
  return async (request: Request, url: URL) => {
    if (url.pathname === "/api/servers/" && request.method === "GET") return Response.json(page([READY]));
    if (url.pathname === "/api/servers/s1/" && request.method === "GET") return Response.json(READY);
    if (url.pathname === "/api/servers/s1/report-tokens/") return Response.json({ results: [] });
    if (url.pathname === "/api/finance/report-keys/") {
      seen.push(url.search);
      return Response.json({ results: keys });
    }
    if (url.pathname === "/api/clients/choices/") return Response.json({ results: [], truncated: false });
    return undefined;
  };
}

async function openServer(user: ReturnType<typeof userEvent.setup>) {
  await user.click(await screen.findByRole("button", { name: "web-1" }));
  return within(await screen.findByRole("dialog", { name: "web-1" }));
}

describe("Report-signing key on the Server sheet", () => {
  it("says a key the server's own Prepare server pinned was trusted from it", async () => {
    const user = userEvent.setup();
    const seen: string[] = [];
    renderApp("/servers", meWith("servers.view", "servers.secrets"), serve([KEY], seen));
    const panel = await openServer(user);
    expect(await panel.findByText("trusted from Prepare server")).toBeInTheDocument();
    expect(panel.getByText(FP_A)).toBeInTheDocument();
    expect(seen).toContain("?server=s1");
  });

  it("keeps a key nobody pinned pending for a person, and a person's trust says so", async () => {
    const user = userEvent.setup();
    const pending: ReportKey = { ...KEY, id: "k2", fingerprint: FP_B, state: "pending", trusted_at: null, trusted_via: null };
    const person: ReportKey = { ...KEY, id: "k3", trusted_via: "person" };
    renderApp("/servers", meWith("servers.view", "finance.view"), serve([pending, person]));
    const panel = await openServer(user);
    expect(await panel.findByText("pending: waiting for a person to compare the fingerprint")).toBeInTheDocument();
    expect(panel.getByText("trusted by a person")).toBeInTheDocument();
    expect(panel.queryByText("trusted from Prepare server")).toBeNull();
  });

  it("is not shown to a server reader without finance or servers.secrets", async () => {
    const user = userEvent.setup();
    const seen: string[] = [];
    renderApp("/servers", meWith("servers.view"), serve([KEY], seen));
    const panel = await openServer(user);
    expect(await panel.findByText("Report token")).toBeInTheDocument();
    expect(panel.queryByText("Report-signing key")).toBeNull();
    expect(seen).toEqual([]);
  });
});
