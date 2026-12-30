import { configure, screen, waitFor, within } from "@testing-library/react";

import { meWith, page } from "@/test/api";
import { renderApp } from "@/test/renderApp";

import type { ClientDetail } from "../fleetApi";
import { initialsOf, ownerOf } from "./hubData";

// the first render of a file pays the module transform: give the waits room on a busy machine
configure({ asyncUtilTimeout: 5000 });

const contact = (id: string, name: string, role_label: string) => ({ id, name, email: "x@example.test", phone: "", role_label });
const CLIENT: ClientDetail = {
  id: "c1", name: "Client A", slug: "client-a", kind: "customer", stage: "uat", status: "active", support_policy: "stop",
  support_until: null, contract_start: null, contract_end: null, notes: "", domain: "a.example.test", version: 1,
  pinned_release: null, pinned_release_tag: null, pin_attention: null, update_eligibility: { allowed: true, reason: "support_active" },
  created_at: "2026-12-02T10:00:00Z", updated_at: "2026-12-02T10:00:00Z",
  contacts: [contact("p1", "Sample Owner", "Owner"), contact("p2", "Sample Manager", "Admin on the platform"), contact("p3", "Lee", "Head teacher")],
  support_whatsapp_url: "chat.whatsapp.com/ABC123",
};
const event = (seq: number, created_at: string) => ({ seq, created_at, action: "clients.created", action_label: "A client was created" });

function serve(client: ClientDetail = CLIENT, events: unknown[] = [], servers: unknown[] = []) {
  return (_request: Request, url: URL) => {
    if (url.pathname === "/api/clients/c1/") return Response.json(client);
    if (url.pathname === "/api/servers/") return Response.json(page(servers));
    if (url.pathname === "/api/audit/") return Response.json({ next: null, previous: null, results: events });
    return undefined;
  };
}
const SERVER = { id: "s1", label: "client-a-staging-1", status: "ready", plan: "Cloud VPS 10", region: "EU", client: "c1", client_name: "Client A" };
const SERVER_2 = { ...SERVER, id: "s2", label: "client-a-prod-1", status: "provisioned" };
const row = (label: string) => screen.getAllByText(label, { selector: "span" }).find((el) => el.className.includes("w-[120px]"))!.parentElement as HTMLElement;

describe("Overview Details, People and Recent activity", () => {
  it("Details follow the board (Owner and WhatsApp as selectable text) and has exactly the board's rows", async () => {
    renderApp("/clients/c1", meWith("clients.view"), serve());
    await waitFor(() => expect(row("Owner")).toHaveTextContent("Sample Owner"));
    expect(row("WhatsApp")).toHaveTextContent("chat.whatsapp.com/ABC123");
    expect(within(row("WhatsApp")).queryByRole("link")).toBeNull();
    const labels = [...document.querySelectorAll("span.w-\\[120px\\]")].map((el) => el.textContent);
    expect(labels).toEqual(["Stage", "Package", "Domain", "Owner", "WhatsApp", "Client since", "Revenue share"]);
  });

  it("Owner and WhatsApp keep their rows with a dash without data", async () => {
    renderApp("/clients/c1", meWith("clients.view"), serve({ ...CLIENT, contacts: [], support_whatsapp_url: null }));
    await waitFor(() => expect(row("Owner")).toHaveTextContent("—"));
    expect(row("WhatsApp")).toHaveTextContent("—");
  });

  it("People show two initials and the panel's own role words; a typed role stays as typed", async () => {
    renderApp("/clients/c1", meWith("clients.view"), serve());
    expect(await screen.findByText("SO")).toBeVisible();
    expect(screen.getByText("SM")).toBeVisible();
    expect(screen.getByText("Head teacher")).toBeVisible();
  });

  it("Recent activity times are the clock today, Yesterday, then the day", async () => {
    const now = Date.now();
    const at = (hours: number) => new Date(now - hours * 3_600_000).toISOString();
    renderApp("/clients/c1", meWith("clients.view", "audit.view"), serve(CLIENT, [event(3, at(0)), event(2, at(24)), event(1, "2026-01-04T10:00:00Z")]));
    const times = await screen.findAllByText(/^(\d\d:\d\d|Yesterday|4 Jan.*)$/);
    expect(times.length).toBe(3);
    expect(times[1]).toHaveTextContent("Yesterday");
  });
});

describe("Overview Platform card and header follow the board", () => {
  it("one real server fills the first row and the empty Production row with Create server stays in place", async () => {
    renderApp("/clients/c1", meWith("clients.view", "servers.view", "servers.manage"), serve(CLIENT, [], [SERVER]));
    expect(await screen.findByText("client-a-staging-1")).toBeVisible();
    expect(screen.getByText("Production · not created")).toBeVisible();
    expect(screen.getByRole("link", { name: "Create server" })).toHaveAttribute("href", "/servers");
  });

  it.each([
    ["somebody who only views servers", ["clients.view", "servers.view"], CLIENT],
    ["an archived client", ["clients.view", "servers.view", "servers.manage"], { ...CLIENT, status: "archived" as const }],
  ])("Create server is not offered for %s", async (_who, permissions, client) => {
    renderApp("/clients/c1", meWith(...permissions), serve(client, [], [SERVER]));
    expect(await screen.findByText("Production · not created")).toBeVisible();
    expect(screen.queryByRole("link", { name: "Create server" })).toBeNull();
  });

  it("a client that went live has its production on the server it has: no empty row and no Create server", async () => {
    renderApp("/clients/c1", meWith("clients.view", "servers.view", "servers.manage"), serve({ ...CLIENT, stage: "live" }, [], [SERVER]));
    expect(await screen.findByText("client-a-staging-1")).toBeVisible();
    expect(screen.queryByText("Production · not created")).toBeNull();
    expect(screen.queryByRole("link", { name: "Create server" })).toBeNull();
  });

  it("two real servers fill both of the board's rows; the empty row is gone", async () => {
    renderApp("/clients/c1", meWith("clients.view", "servers.view"), serve(CLIENT, [], [SERVER, SERVER_2]));
    expect(await screen.findByText("client-a-prod-1")).toBeVisible();
    expect(screen.queryByText("Production · not created")).toBeNull();
  });

  it("without servers.view the Platform card keeps its place and says so; the header has no Manage client", async () => {
    renderApp("/clients/c1", meWith("clients.view"), serve());
    expect(await screen.findByRole("heading", { name: "Platform", level: 2 })).toBeVisible();
    expect(screen.getAllByText("Not available for your role").length).toBeGreaterThan(0);
    expect(screen.queryByRole("link", { name: "Manage client" })).toBeNull();
  });
});

describe("hub helpers", () => {
  it("initials are two letters of the first two words", () => {
    expect(initialsOf("Sample Owner 01")).toBe("SO");
    expect(initialsOf("Lee")).toBe("L");
  });
  it("the owner is the contact whose role says Owner", () => {
    expect(ownerOf([{ role_label: "Head" }, { role_label: " owner " }])?.role_label).toBe(" owner ");
    expect(ownerOf([{ role_label: "Head" }])).toBeUndefined();
  });
});
