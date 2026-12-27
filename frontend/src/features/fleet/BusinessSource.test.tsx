import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { meWith, page, requestsOf } from "@/test/api";
import { renderApp } from "@/test/renderApp";

import type { ClientDetail, Server } from "./fleetApi";

const CLIENT: ClientDetail = {
  id: "c1", name: "Client A", slug: "client-a", kind: "customer", stage: "uat", status: "active", support_policy: "stop",
  support_until: null, contract_start: null, contract_end: null, notes: "", domain: "", version: 3,
  pinned_release: null, pinned_release_tag: null, pin_attention: null, business_source: "s0",
  update_eligibility: { allowed: true, reason: "support_active" },
  created_at: "2026-01-01T00:00:00Z", updated_at: "2026-01-01T00:00:00Z", contacts: [],
};
const SERVER: Server = {
  id: "s1", label: "web-1", provider: "Provider X", region: "eu", address: "198.51.100.7", os: "Debian 13",
  vcpu: 2, ram_mb: 4096, disk_gb: 80, status: "ready", renewal_date: null, ssh_host_key_fingerprint: "", notes: "",
  client: "c1", provider_ref: "", plan: "", maintenance: null, client_name: "Client A", installed_release: null,
  installed_release_tag: null, installed_recorded_at: null, installed_attention: null, archived_at: null, version: 5,
  created_at: "2026-01-01T00:00:00Z", updated_at: "2026-01-01T00:00:00Z", business_source: false, client_version: 3,
};

function serve(server: Server = SERVER, posted: unknown[] = []) {
  return async (request: Request, url: URL) => {
    if (url.pathname === "/api/clients/" && request.method === "GET") return Response.json(page([CLIENT]));
    if (url.pathname === "/api/clients/c1/") return Response.json(CLIENT);
    if (url.pathname === "/api/servers/" && request.method === "GET") return Response.json(page([server]));
    if (url.pathname === "/api/servers/s1/") return Response.json(server);
    if (url.pathname === "/api/clients/choices/") return Response.json({ results: [], truncated: false });
    if (url.pathname === "/api/clients/c1/business-source/" && request.method === "POST") {
      posted.push(await request.json());
      return Response.json({ id: "c1", version: 4, business_source: "s1" });
    }
    return undefined;
  };
}

describe("The client's business link", () => {
  it("shows on the client's sheet only to a holder of clients.business_metrics", async () => {
    const user = userEvent.setup();
    renderApp("/clients", meWith("clients.view", "clients.business_metrics"), serve());
    await user.click(await screen.findByRole("button", { name: "More: Client A" }));
  await user.click(await screen.findByRole("menuitem", { name: "Quick details" }));
    const sheet = within(await screen.findByRole("dialog", { name: "Client A" }));
    expect(await sheet.findByRole("link", { name: "Business numbers" })).toHaveAttribute("href", "/clients/c1/business");
  });

  it("is hidden without it, and so is the nav item", async () => {
    const user = userEvent.setup();
    renderApp("/clients", meWith("clients.view", "clients.manage", "servers.view"), serve());
    await user.click(await screen.findByRole("button", { name: "More: Client A" }));
  await user.click(await screen.findByRole("menuitem", { name: "Quick details" }));
    const sheet = within(await screen.findByRole("dialog", { name: "Client A" }));
    await sheet.findByText("Support policy");
    expect(sheet.queryByRole("link", { name: "Business numbers" })).toBeNull();
    expect(screen.queryByRole("link", { name: "Business numbers" })).toBeNull();
  });
});

describe("The server's business source", () => {
  it("servers.manage makes another server the source, on the client's version", async () => {
    const user = userEvent.setup();
    const posted: unknown[] = [];
    const { fetch } = renderApp("/servers", meWith("servers.manage"), serve(SERVER, posted));
    await user.click(await screen.findByRole("button", { name: "web-1" }));
    const sheet = within(await screen.findByRole("dialog", { name: "web-1" }));
    expect(await sheet.findByText("Not counted from this server")).toBeVisible();
    await user.click(sheet.getByRole("button", { name: "Count from this server" }));
    const confirm = within(await screen.findByRole("alertdialog"));
    await user.click(confirm.getByRole("button", { name: "Count from this server" }));
    await waitFor(() => expect(posted).toEqual([{ server: "s1", version: 3 }]));
    expect(requestsOf(fetch).filter((line) => line.includes("/business/"))).toEqual([]); // never the numbers
  });

  it("a reader sees whether it counts, with nothing to change", async () => {
    const user = userEvent.setup();
    renderApp("/servers", meWith("servers.view"), serve({ ...SERVER, business_source: true }));
    await user.click(await screen.findByRole("button", { name: "web-1" }));
    const sheet = within(await screen.findByRole("dialog", { name: "web-1" }));
    expect(await sheet.findByText("Counted from this server")).toBeVisible();
    expect(sheet.queryByRole("button", { name: "Count from this server" })).toBeNull();
  });
});
