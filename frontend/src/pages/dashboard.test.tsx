import { screen, waitFor, within } from "@testing-library/react";

import { meWith, page, requestsOf } from "@/test/api";
import { renderApp } from "@/test/renderApp";

const CLIENT = {
  id: "c1", name: "Client A", slug: "client-a", kind: "customer", stage: "live", status: "active", support_policy: "stop",
  support_until: "2026-01-01", contract_start: null, contract_end: null, notes: "", version: 1,
  pinned_release: "r1", pinned_release_tag: "v1.0.0", pin_attention: "integrity_alert",
  update_eligibility: { allowed: false, reason: "support_ended_policy_stop" },
  created_at: "2026-01-01T00:00:00Z", updated_at: "2026-01-01T00:00:00Z",
};

function inDays(days: number): string {
  const day = new Date();
  day.setDate(day.getDate() + days);
  return `${day.getFullYear()}-${String(day.getMonth() + 1).padStart(2, "0")}-${String(day.getDate()).padStart(2, "0")}`;
}

const SERVER = {
  id: "s1", label: "web-1", provider: "", region: "", address: "", os: "", vcpu: null, ram_mb: null, disk_gb: null,
  status: "ready", renewal_date: inDays(10), ssh_host_key_fingerprint: "", notes: "", client: null, client_name: null,
  installed_release: null, installed_release_tag: null, installed_recorded_at: null, installed_attention: null,
  archived_at: null, version: 1, created_at: "2026-01-01T00:00:00Z", updated_at: "2026-01-01T00:00:00Z",
};

/** Counts the server would send: a different number per filter, so each card shows its own figure. */
function serve(_request: Request, url: URL) {
  const params = url.searchParams;
  if (url.pathname === "/api/clients/") {
    if (params.get("page_size") === "1") {
      const count = { uat: 3, live: 7 }[params.get("stage") ?? ""] ?? { active: 9, suspended: 1, archived: 4 }[params.get("status") ?? ""] ?? 10;
      return Response.json({ ...page([]), count });
    }
    return Response.json(page([CLIENT]));
  }
  if (url.pathname === "/api/servers/") {
    if (params.get("page_size") === "1") {
      return Response.json({ ...page([]), count: { planned: 2, provisioned: 1, ready: 5, decommissioned: 6 }[params.get("status") ?? ""] ?? 0 });
    }
    return Response.json(page([SERVER]));
  }
  if (url.pathname === "/api/releases/") {
    return Response.json({ ...page([]), count: params.get("integrity_alert") === "true" ? 2 : params.get("withdrawn") === "true" ? 8 : 0 });
  }
  if (url.pathname === "/api/audit/") {
    return Response.json({ next: null, previous: null, results: [{ seq: 1, created_at: "2026-12-01T10:00:00Z", actor_id: "u1",
      actor_label: "op@example.test", action: "clients.update", target_type: "client", target_id: "c1", outcome: "success",
      request_id: "", ip: "", details: {}, hash: "" }] });
  }
  return undefined;
}

describe("Overview dashboard", () => {
  it("shows the server's numbers, charts, what needs attention and recent activity to a full reader", async () => {
    const { fetch } = renderApp("/overview", meWith("clients.view", "servers.view", "releases.view", "audit.view"), serve);
    const figures = within(await screen.findByRole("region", { name: "Key figures" }));
    expect(await figures.findByRole("link", { name: "Clients: 10" })).toHaveAttribute("href", "/clients");
    expect(figures.getByText("7 live · 3 in UAT")).toBeInTheDocument();
    expect(await figures.findByRole("link", { name: "Servers ready: 5" })).toBeInTheDocument();
    expect(await figures.findByRole("link", { name: "Releases with an integrity alert: 2" })).toBeInTheDocument();
    expect(figures.getByText("8 withdrawn")).toBeInTheDocument();
    expect(await figures.findByText("Active clients without updates")).toBeInTheDocument();

    const clients = within(await screen.findByRole("figure", { name: "Clients by status" }));
    expect(clients.getByText("Archived").nextSibling?.nextSibling).toHaveTextContent("4");
    const servers = within(await screen.findByRole("figure", { name: "Servers by status" }));
    expect(servers.getByText("Decommissioned").nextSibling?.nextSibling).toHaveTextContent("6");

    const attention = within(screen.getByRole("region", { name: "Needs attention" }));
    expect(await attention.findByText(/Pinned release v1.0.0: Integrity alert/)).toBeInTheDocument();
    expect(attention.getByText(/the contract says to stop updates/)).toBeInTheDocument();
    expect(attention.getByText("Renews in 10 days.")).toBeInTheDocument();
    expect(attention.getAllByRole("link", { name: /Client A/ })[0]).toHaveAttribute("href", "/clients/c1?tab=platform");
    expect(attention.getByRole("link", { name: /web-1/ })).toHaveAttribute("href", "/servers?server=s1");

    expect(await within(screen.getByRole("region", { name: "Recent activity" })).findByText(/clients.update/)).toBeInTheDocument();
    expect(requestsOf(fetch)).toContain("GET /api/audit/?page_size=8");
    expect(requestsOf(fetch)).toContain("GET /api/clients/?status=active&page_size=200");
  });

  it("asks for nothing and shows nothing the user may not read", async () => {
    const { fetch } = renderApp("/overview", meWith("servers.view"), serve);
    const figures = within(await screen.findByRole("region", { name: "Key figures" }));
    expect(await figures.findByRole("link", { name: "Servers ready: 5" })).toBeInTheDocument();
    expect(figures.queryByText("Clients")).toBeNull();
    expect(screen.queryByRole("region", { name: "Recent activity" })).toBeNull();
    expect(screen.queryByRole("figure", { name: "Clients by status" })).toBeNull();
    await waitFor(() => expect(requestsOf(fetch).some((line) => line.includes("/api/servers/?page_size=200"))).toBe(true));
    const asked = requestsOf(fetch);
    for (const path of ["/api/clients/", "/api/releases/", "/api/audit/"]) expect(asked.filter((line) => line.includes(path))).toEqual([]);
  });

  it("never shows a number before the server sent it", async () => {
    renderApp("/overview", meWith("clients.view"), () => new Promise<Response>(() => undefined)); // never answers
    const figures = within(await screen.findByRole("region", { name: "Key figures" }));
    expect(figures.getByRole("status", { name: "Loading Clients" })).toBeInTheDocument();
    expect(figures.queryByText(/^\d+$/)).toBeNull();
  });
});
