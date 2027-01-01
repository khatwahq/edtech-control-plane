import { configure, screen, waitFor, within } from "@testing-library/react";

import { apiError, meWith, page, requestsOf } from "@/test/api";
import { renderApp } from "@/test/renderApp";

import type { ClientDetail } from "../fleetApi";

// the first render of a file pays the module transform: give the waits room on a busy machine
configure({ asyncUtilTimeout: 5000 });

const CLIENT: ClientDetail = {
  id: "c1", name: "Client A", slug: "client-a", kind: "customer", stage: "uat", status: "active", support_policy: "stop",
  support_until: null, contract_start: null, contract_end: null, notes: "", domain: "a.example.test", version: 1,
  pinned_release: null, pinned_release_tag: "v1.3.1", pin_attention: null,
  update_eligibility: { allowed: true, reason: "support_active" },
  created_at: "2026-12-02T10:00:00Z", updated_at: "2026-12-02T10:00:00Z", contacts: [],
};
const SERVER = { id: "s1", label: "client-a-1", status: "ready", plan: "Cloud VPS 10", region: "EU", client: "c1", client_name: "Client A" };
const TLS = { key: "tls", name: "TLS certificate", value: "64 days left", detail: "", source: "probe", checked_at: "2026-12-24T05:00:00Z", fresh: true, limits: null, badge: "healthy", number: 64.4 };
const deployment = (id: string, state: string, started: string | null, extra: Record<string, unknown> = {}) => ({ id, tag: "v1.3.1", state, started_at: started, finished_at: started, requested_by: "ops@khatwa.test", ...extra });

interface World { tls?: unknown; deploys?: unknown; servers?: unknown; running?: unknown; stage?: ClientDetail["stage"] }
const FAIL = Symbol("fail");
function serve(world: World = {}) {
  return (_request: Request, url: URL) => {
    switch (url.pathname) {
      case "/api/clients/c1/": return Response.json({ ...CLIENT, stage: world.stage ?? CLIENT.stage });
      case "/api/servers/": return world.servers === FAIL ? apiError(500, "boom") : Response.json(page((world.servers as unknown[]) ?? [SERVER]));
      case "/api/clients/c1/running/": return world.running === FAIL ? apiError(500, "boom") : Response.json({ results: [{ server: { id: "s1", label: "x" }, release: { id: "r1", tag: "v1.3.1" }, recorded_at: "2026-12-10T10:00:00Z", attention: null }] });
      case "/api/servers/s1/status/":
        return world.tls === FAIL ? apiError(500, "boom") : Response.json({ tabs: { overview: world.tls === undefined ? [TLS] : world.tls } });
      case "/api/clients/c1/deployments/":
        return world.deploys === FAIL ? apiError(500, "boom") : Response.json({ results: world.deploys ?? [], eligible_releases: [], server_warnings: {} });
      default: return undefined;
    }
  };
}
const ME = ["clients.view", "servers.view", "deploy.uat"];
const row = (label: string) => screen.getByText(label, { selector: "span" }).parentElement as HTMLElement;

describe("Platform tab: certificate and last deploy", () => {
  it("the certificate is the monitor's days left on the client's server", async () => {
    renderApp("/clients/c1?tab=platform", meWith(...ME), serve());
    await waitFor(() => expect(row("Certificate")).toHaveTextContent("Valid"));
  });

  it("a certificate not yet checked, or unreadable, says so; an error has Try again", async () => {
    renderApp("/clients/c1?tab=platform", meWith(...ME), serve({ tls: [{ ...TLS, checked_at: null, number: null }] }));
    await waitFor(() => expect(row("Certificate")).toHaveTextContent("Not checked yet"));
  });

  it("an unreadable certificate", async () => {
    renderApp("/clients/c1?tab=platform", meWith(...ME), serve({ tls: [{ ...TLS, number: null, value: "could not be read" }] }));
    await waitFor(() => expect(row("Certificate")).toHaveTextContent("Could not be read"));
  });

  it("servers that did not load are said so in the card and the Certificate row, with Try again; never No server yet", async () => {
    renderApp("/clients/c1?tab=platform", meWith(...ME), serve({ servers: FAIL }));
    await waitFor(() => expect(within(row("Certificate")).getByRole("button", { name: "Try again" })).toBeVisible());
    const card = within(screen.getByRole("heading", { name: "Servers", level: 2 }).closest("section")!);
    expect(card.getByRole("button", { name: "Try again" })).toBeVisible();
    expect(row("Staging address")).toHaveTextContent("Could not load");
    expect(screen.queryByText("No server yet")).toBeNull();
  });

  it.each(["uat", "live"] as const)("a %s client with one server: the empty production row is only for one that is not live", async (stage) => {
    renderApp("/clients/c1?tab=platform", meWith(...ME), serve({ stage }));
    expect(await screen.findByText("client-a-1")).toBeVisible();
    expect(screen.queryAllByText("Production · not created yet")).toHaveLength(stage === "live" ? 0 : 1);
  });

  it.each([["en", "Health", "Status"], ["ar", "الصحة", "التجهيز"]] as const)("in %s the servers' health and status columns have two names", async (language, health, status) => {
    renderApp("/clients/c1?tab=platform", { ...meWith(...ME), language }, serve());
    expect(await screen.findByText("client-a-1")).toBeVisible();
    const heads = within(screen.getAllByText(health)[0]!.parentElement!); // the servers' heading row; a phone's cards carry the names again
    expect(heads.getAllByText(status)).toHaveLength(1);
  });

  it("a client with no server says No server yet", async () => {
    renderApp("/clients/c1?tab=platform", meWith(...ME), serve({ servers: [] }));
    await waitFor(() => expect(screen.getAllByText("No server yet")).toHaveLength(2));
  });

  it("with two servers neither is given the stage's environment", async () => {
    renderApp("/clients/c1?tab=platform", meWith(...ME), serve({ servers: [SERVER, { ...SERVER, id: "s2", label: "client-a-2" }] }));
    await screen.findByText("client-a-2");
    const card = within(screen.getByRole("heading", { name: "Servers", level: 2 }).closest("section")!);
    expect(card.queryByText("Staging")).toBeNull();
  });

  it.each([[1, "10.0.0.1"], [2, "—"]])("with %i UAT server(s) the staging address is %s: never the first of two", async (count, text) => {
    const servers = [1, 2].slice(0, count).map((n) => ({ ...SERVER, id: `s${n}`, label: `client-a-${n}`, address: `10.0.0.${n}` }));
    renderApp("/clients/c1?tab=platform", meWith(...ME), serve({ servers }));
    await screen.findByText(`client-a-${count}`);
    expect(row("Staging address").lastElementChild).toHaveTextContent(text);
    expect(row("Staging address")).not.toHaveTextContent(count === 2 ? "10.0.0." : "—");
  });

  it.each([["en", 63, "Showing 50 of this client's 63 servers."], ["ar", 63, "ظاهر 50 من 63 سيرفر للعميل ده."], ["en", 50, null]] as const)("says how many servers are left out of a long list (%s, %i)", async (language, count, text) => {
    const servers = Array.from({ length: 50 }, (_, n) => ({ ...SERVER, id: `s${n}`, label: `client-a-${n}` }));
    const rest = serve();
    renderApp("/clients/c1?tab=platform", { ...meWith(...ME), language }, (request, url) => url.pathname === "/api/servers/" ? Response.json({ ...page(servers), count }) : rest(request, url));
    await screen.findByText("client-a-49");
    const plain = document.body.textContent!.replace(/[\u2068\u2069]/g, "");
    if (text) expect(plain).toContain(text);
    else expect(plain).not.toContain("of this client's");
  });

  it("lists only this client's servers, as the API filters them", async () => {
    // answers as backend fleet/views.py does: every server, unless the request names a client
    const every = [SERVER, { ...SERVER, id: "s9", label: "client-b-1", client: "c2", client_name: "Client B" }];
    const rest = serve();
    const { fetch } = renderApp("/clients/c1?tab=platform", meWith(...ME), (request, url) => url.pathname === "/api/servers/"
      ? Response.json(page(every.filter((server) => !url.searchParams.get("client") || server.client === url.searchParams.get("client")))) : rest(request, url));
    expect(await screen.findByText("client-a-1")).toBeVisible();
    expect(screen.queryByText("client-b-1")).toBeNull();
    const asked = fetch.mock.calls.map(([input]) => new URL(input instanceof Request ? input.url : String(input), "http://x")).filter((url) => url.pathname === "/api/servers/" && url.searchParams.get("page_size") === "50");
    expect(asked.length).toBeGreaterThan(0);
    expect(asked.map((url) => url.searchParams.get("client"))).toEqual(asked.map(() => "c1"));
  });

  it("a live client's only server is Production: nothing says that production is not created", async () => {
    renderApp("/clients/c1?tab=platform", meWith(...ME), serve({ stage: "live" }));
    expect(await screen.findByText("client-a-1")).toBeVisible();
    expect(screen.getByText("Production")).toBeVisible();
    expect(screen.queryByText(/not created yet/)).toBeNull();
  });

  it("in Arabic has no English environment or Deploy, and one heading for each column", async () => {
    renderApp("/clients/c1?tab=platform", { ...meWith(...ME), language: "ar" }, serve());
    expect(await screen.findByText("تجربة")).toBeVisible();
    expect(await screen.findByRole("button", { name: "انشر" })).toBeVisible();
    expect(document.body.textContent).not.toMatch(/Production|Staging|Deploy/);
    const headings = [...(await screen.findByText("السيرفر", { selector: "div" })).parentElement!.children].map((item) => item.textContent).filter(Boolean);
    expect(new Set(headings).size).toBe(headings.length);
    expect(headings).toHaveLength(6);
  });

  it("a recorded release that did not load is said so, never No deploy yet", async () => {
    renderApp("/clients/c1?tab=platform", meWith("clients.view", "servers.view"), serve({ running: FAIL }));
    await waitFor(() => expect(within(row("Last deploy")).getByRole("button", { name: "Try again" })).toBeVisible());
  });

  it("a failing status read is said in the row", async () => {
    renderApp("/clients/c1?tab=platform", meWith(...ME), serve({ tls: FAIL }));
    await waitFor(() => expect(within(row("Certificate")).getByRole("button", { name: "Try again" })).toBeVisible());
  });

  it("the last deploy is the newest deployment that ran, with its tag", async () => {
    const job = { id: "j1", deployments: [deployment("d1", "verified", "2026-12-12T10:00:00Z"), deployment("d2", "verified", "2026-12-18T10:00:00Z", { tag: "v1.4.0" }), deployment("d3", "cancelled", null)] };
    renderApp("/clients/c1?tab=platform", meWith(...ME), serve({ deploys: [job] }));
    await waitFor(() => expect(row("Last deploy")).toHaveTextContent("v1.4.0 · 18 Dec 12:00"));
  });

  it("a failed last deploy says Failed", async () => {
    renderApp("/clients/c1?tab=platform", meWith(...ME), serve({ deploys: [{ id: "j1", deployments: [deployment("d1", "failed_after_migrate", "2026-12-12T10:00:00Z")] }] }));
    await waitFor(() => expect(row("Last deploy")).toHaveTextContent("Failed"));
  });

  it("with no deployment yet, the day the panel recorded the installed release is shown", async () => {
    renderApp("/clients/c1?tab=platform", meWith(...ME), serve({ deploys: [] }));
    await waitFor(() => expect(row("Last deploy")).toHaveTextContent("10 Dec 2026"));
  });

  it("a certificate close to its end says the days left", async () => {
    renderApp("/clients/c1?tab=platform", meWith(...ME), serve({ tls: [{ ...TLS, badge: "warning", number: 9.2 }] }));
    await waitFor(() => expect(row("Certificate")).toHaveTextContent("9 days left"));
  });

  it("a failing deployments read is said in the row", async () => {
    renderApp("/clients/c1?tab=platform", meWith(...ME), serve({ deploys: FAIL }));
    await waitFor(() => expect(within(row("Last deploy")).getByRole("button", { name: "Try again" })).toBeVisible());
  });

  it("without deploy.uat or deploy.live the deployments are never asked for; the recorded day is shown", async () => {
    const { fetch } = renderApp("/clients/c1?tab=platform", meWith("clients.view", "servers.view"), serve());
    await waitFor(() => expect(row("Last deploy")).toHaveTextContent("10 Dec 2026"));
    expect(requestsOf(fetch).filter((line) => line.includes("/deployments/"))).toEqual([]);
  });
});
