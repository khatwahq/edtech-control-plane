import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import type { FleetRow, FleetStatus } from "@/features/status/statusApi";
import { api } from "@/lib/api/api";
import { apiError, chooseOption, meWith, page, requestsOf } from "@/test/api";
import { renderApp } from "@/test/renderApp";

import { agoOf, certificateOf, healthNote, healthOf, serversOf, specsOf } from "./serversBoardData";

const NOW = "2026-12-27T18:00:00Z";
const ROW: FleetRow = {
  id: "s1", label: "client-01-prod", client_id: "c1", client_name: "Client One", stage: "live", provider: "Contabo", address: "198.51.100.7", vcpu: 8, ram_mb: 24576, disk_gb: 400,
  status: "ready", state: "ok", since: null, version: "v1.3.1", cpu_pct: 1, mem_pct: 1, disk_pct: 1, p95_ms: 1, errors_5xx_pct: 0, uptime_30d: 100, last_report_at: "2026-12-27T17:58:00Z",
  report_fresh: true, alerts: { critical: 0, warning: 0, info: 0 }, features_days_left: null, certificate_days_left: 62, renewal_date: null, worst: 0,
};
const ROWS: FleetRow[] = [
  { ...ROW, id: "s2", label: "client-02-uat", client_name: "Client Two", stage: "uat", state: "down", version: null, last_report_at: "2026-12-26T17:00:00Z", certificate_days_left: -2 },
  { ...ROW, id: "s3", label: "client-03-prod", client_name: "Client Three", alerts: { critical: 0, warning: 1, info: 0 }, provider: "Hetzner", certificate_days_left: 9 },
  ROW,
  { ...ROW, id: "s4", label: "spare-1", client_id: null, client_name: null, stage: null, status: "planned", state: "unknown", address: "203.0.113.9", vcpu: null, ram_mb: null, disk_gb: null, version: null, last_report_at: null, certificate_days_left: null },
];
const fleetOf = (rows: FleetRow[]) => ({ results: rows, providers: ["Contabo", "Hetzner"], clients: [], now: NOW, summary: { servers: rows.length, by_state: {}, critical_alerts: 0, warning_alerts: 0, renewing_soon: 0 } }) as unknown as FleetStatus;
const serve = (rows = ROWS, more: (url: URL) => Response | undefined = () => undefined) => (_request: Request, url: URL) => {
  const answer = more(url);
  if (answer) return answer;
  if (url.pathname === "/api/monitoring/fleet/") return Response.json(fleetOf(rows));
  if (url.pathname === "/api/clients/choices/") return Response.json({ results: [], truncated: false });
  if (url.pathname === "/api/servers/") return Response.json(page([]));
  return undefined;
};
const OLD = { id: "s9", label: "old-1", client: null, client_name: null, provider: "Contabo", address: "", vcpu: 4, ram_mb: 8192, disk_gb: 150, status: "ready", installed_release_tag: null, renewal_date: null, archived_at: "2026-12-01T09:00:00Z", version: 1 };
const names = () => screen.getAllByRole("link").map((link) => link.getAttribute("title")).filter(Boolean);
const VIEWER = meWith("servers.view");

describe("Servers page", () => {
  it("without a servers permission: no link and no data on a direct URL", async () => {
    const { fetch } = renderApp("/servers", meWith("clients.view"), serve());
    expect(await screen.findByText("You don't have access to this page")).toBeVisible();
    expect(screen.queryByRole("link", { name: "Servers" })).toBeNull();
    expect(requestsOf(fetch).filter((line) => /servers|fleet/.test(line))).toEqual([]);
  });

  it.each(["servers.view", "servers.manage", "servers.set_host_key"])("opens with %s; only servers.manage may create", async (key) => {
    renderApp("/servers", meWith(key), serve());
    expect(await screen.findByRole("row", { name: /client-01-prod/ })).toHaveTextContent("Client OneProductionv1.3.1ProductionRunninglast report 2 min ago8 vCPU · 24 GB · 400 GBv1.3.1in 62 days");
    expect(screen.queryAllByRole("button", { name: "New server" })).toHaveLength(key === "servers.manage" ? 1 : 0);
  });

  it("keeps the server's order, and a row leads to the server page", async () => {
    renderApp("/servers", VIEWER, serve());
    await screen.findByRole("row", { name: /client-01-prod/ });
    expect(names()).toEqual(["client-02-uat", "client-03-prod", "client-01-prod", "spare-1"]);
    expect(screen.getByRole("link", { name: "client-01-prod" })).toHaveAttribute("href", "/fleet/servers/s1/status");
    expect(screen.getByText("4 of 4 servers · click a row to open the server page")).toBeVisible();
  });

  it("on a phone a long name wraps instead of being cut, and in Arabic the role is «إنتاج» or «تجربة»", async () => {
    renderApp("/servers", { ...VIEWER, language: "ar" }, serve());
    const uat = await screen.findByRole("row", { name: /client-02-uat/ });
    expect(within(uat).getAllByText("تجربة").length).toBeGreaterThan(0);
    expect(within(screen.getByRole("row", { name: /client-01-prod/ })).getAllByText("إنتاج").length).toBeGreaterThan(0);
    expect(document.body.textContent).not.toMatch(/Production|Staging/);
    for (const text of ["client-02-uat", "Client Two"]) expect(within(uat).getByText(text)).toHaveClass("max-[640px]:whitespace-normal", "max-[640px]:wrap-anywhere");
  });

  it("every pill's number is what a click on it shows, and All is their sum", async () => {
    const user = userEvent.setup();
    const { router } = renderApp("/servers", VIEWER, serve());
    await screen.findByRole("row", { name: /client-01-prod/ });
    const pills = within(screen.getByRole("group", { name: "Health" }));
    expect(pills.getAllByRole("button").map((pill) => pill.textContent)).toEqual(["All4", "Running1", "Warning1", "Down1", "Maintenance0", "Unknown1"]);
    await user.click(pills.getByRole("button", { name: /Down/ }));
    expect(names()).toEqual(["client-02-uat"]);
    expect(router.state.location.search).toBe("?health=down");
    expect(pills.getByRole("button", { name: /All/ })).toHaveTextContent("All4");
  });

  it("filters by role and provider and searches the label, the client and the address", async () => {
    const user = userEvent.setup();
    renderApp("/servers", VIEWER, serve());
    await screen.findByRole("row", { name: /client-01-prod/ });
    await chooseOption(user, screen.getByRole("combobox", { name: "Role" }), "Production");
    expect(names()).toEqual(["client-03-prod", "client-01-prod"]);
    await chooseOption(user, screen.getByRole("combobox", { name: "Provider" }), "Hetzner");
    expect(names()).toEqual(["client-03-prod"]);
    await chooseOption(user, screen.getByRole("combobox", { name: "Role" }), "Role: any");
    await chooseOption(user, screen.getByRole("combobox", { name: "Provider" }), "Provider: any");
    await user.type(screen.getByRole("searchbox"), "203.0.113");
    await waitFor(() => expect(names()).toEqual(["spare-1"]));
    await user.clear(screen.getByRole("searchbox"));
    await user.type(screen.getByRole("searchbox"), "client two");
    await waitFor(() => expect(names()).toEqual(["client-02-uat"]));
  });

  it("says that nothing matches and clears the filters", async () => {
    const user = userEvent.setup();
    renderApp("/servers?health=maintenance&search=prod", VIEWER, serve());
    expect(await screen.findByText('Nothing matches Maintenance, "prod". Clear the filters to see all 4 servers.')).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Clear filters" }));
    expect(names()).toHaveLength(4);
  });

  it("no servers at all", async () => {
    renderApp("/servers", VIEWER, serve([]));
    expect(await screen.findByText("No servers yet")).toBeVisible();
  });

  it("a list that cannot be loaded says so and offers to try again", async () => {
    renderApp("/servers", VIEWER, serve(ROWS, (url) => (url.pathname === "/api/monitoring/fleet/" ? apiError(503, "unavailable") : undefined)));
    expect(await screen.findByRole("alert")).toHaveTextContent("We could not load the servers");
    expect(screen.getByRole("button", { name: "Try again" })).toBeVisible();
    expect(screen.queryByText("No servers yet")).toBeNull();
  });

  it("archived and decommissioned servers are one click away and open their details", async () => {
    const user = userEvent.setup();
    renderApp("/servers", VIEWER, serve(ROWS, (url) => (url.pathname === "/api/servers/" && url.searchParams.get("archived") === "true" ? Response.json(page([OLD])) : undefined)));
    await screen.findByRole("row", { name: /client-01-prod/ });
    expect(screen.getByRole("heading", { level: 1 }).parentElement).toHaveTextContent("Servers4");
    await user.click(screen.getByRole("button", { name: "Archived and decommissioned" }));
    expect(await screen.findByRole("row", { name: /old-1/ })).toHaveTextContent("Archived");
    expect(screen.getByRole("link", { name: "old-1" })).toHaveAttribute("href", "/servers?closed=true&server=s9");
    // this view's own number, not the live list's
    expect(screen.getByRole("heading", { level: 1 }).parentElement).toHaveTextContent("Servers1");
    expect(screen.getByText("1 of 1 server")).toBeVisible();
  });

  it("the archived view counts every server it holds when it lists only the first 100", async () => {
    renderApp("/servers?closed=true", VIEWER, serve(ROWS, (url) => (url.pathname === "/api/servers/" && url.searchParams.get("archived") === "true"
      ? Response.json({ count: 130, next: "/api/servers/?page=2", previous: null, results: [OLD] }) : undefined)));
    expect(await screen.findByText("1 of 130 servers")).toBeVisible();
    expect(screen.getByText("Only the first 100 of each kind are listed here, by name.")).toBeVisible();
    expect(screen.getByRole("heading", { level: 1 }).parentElement).toHaveTextContent("Servers130");
  });

  it.each(["Back", "the close button"])("a row of the archived view keeps the filters and adds one step to the history: %s", async (way) => {
    const user = userEvent.setup();
    const list = "?closed=true&search=old&provider=Contabo";
    const { router } = renderApp("/", VIEWER, serve(ROWS, (url) => {
      if (url.pathname === "/api/servers/s9/") return Response.json(OLD);
      return url.pathname === "/api/servers/" && url.searchParams.get("archived") === "true" ? Response.json(page([OLD])) : undefined;
    }));
    await act(() => router.navigate(`/servers${list}`));
    await user.click(await screen.findByRole("link", { name: "old-1" }));
    const sheet = await screen.findByRole("dialog");
    expect(router.state.location.search).toBe(`${list}&server=s9`);
    if (way === "Back") await act(() => router.navigate(-1));
    else await user.click(within(sheet).getByRole("button", { name: "Close" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(router.state.location.search).toBe(list);
    await act(() => router.navigate(-1)); // the page before the list: nothing repeated in between
    expect(router.state.location.pathname).toBe("/");
  });

  it("a server created on an empty list appears at once", async () => {
    const user = userEvent.setup();
    let created = false;
    renderApp("/servers", meWith("servers.view", "servers.manage"), (request, url) => {
      if (url.pathname === "/api/servers/" && request.method === "POST") {
        created = true;
        return Response.json({ ...OLD, id: "s1", label: "client-01-prod", archived_at: null }, { status: 201 });
      }
      return serve(created ? [ROW] : [])(request, url);
    });
    await screen.findByText("No servers yet");
    await user.click(screen.getAllByRole("button", { name: "New server" })[0]!);
    const form = within(await screen.findByRole("dialog"));
    await user.type(form.getByRole("textbox", { name: "Label" }), "client-01-prod");
    await user.click(form.getByRole("button", { name: "Create server" }));
    expect(await screen.findByRole("row", { name: /client-01-prod/ })).toBeVisible();
    expect(screen.queryByText("No servers yet")).toBeNull();
  });

  it.each(["Servers", "Clients"] as const)("a write that changes %s asks for the list again", async (tag) => {
    const { fetch, store } = renderApp("/servers", VIEWER, serve());
    await screen.findByRole("row", { name: /client-01-prod/ });
    const asked = () => requestsOf(fetch).filter((line) => line.includes("/api/monitoring/fleet/")).length;
    const before = asked();
    act(() => { store.dispatch(api.util.invalidateTags([tag])); });
    await waitFor(() => expect(asked()).toBe(before + 1));
  });

  it("the sidebar counts the servers the page lists, without the decommissioned ones", async () => {
    renderApp("/servers", VIEWER, serve(ROWS, (url) => (url.pathname === "/api/servers/"
      ? Response.json({ ...page([]), count: url.searchParams.get("status") === "decommissioned" ? 3 : 7 }) : undefined)));
    await screen.findByRole("row", { name: /client-01-prod/ });
    await waitFor(() => expect(screen.getAllByRole("link", { name: /^Servers/ })[0]).toHaveTextContent("Servers4"));
  });
});

describe("a server's row in words", () => {
  it("an open alert or a silent agent is a warning; maintenance wins over everything", () => {
    expect(healthOf(ROW)).toBe("running");
    expect(healthOf({ ...ROW, state: "silent" })).toBe("warning");
    expect(healthOf({ ...ROW, alerts: { critical: 1, warning: 0, info: 0 } })).toBe("warning");
    expect(healthOf({ ...ROW, probe_fresh: false })).toBe("unknown"); // an old "ok" proves nothing
    expect(healthOf({ ...ROW, state: "down", status: "maintenance" })).toBe("maintenance");
  });

  it("counts servers in words", () => {
    expect([0, 1, 2, 3, 10, 11, 103].map((n) => serversOf(n, "ar"))).toEqual(["0 سيرفر", "سيرفر واحد", "سيرفرين", "3 سيرفرات", "10 سيرفرات", "11 سيرفر", "103 سيرفرات"]);
    expect([1, 2].map((n) => serversOf(n, "en"))).toEqual(["1 server", "2 servers"]);
  });

  it("times and certificates in Egyptian Arabic", () => {
    expect(healthNote(ROW, NOW, "ar")).toBe("آخر تقرير من دقيقتين");
    expect(agoOf("2026-12-27T15:00:00Z", NOW, "ar")).toBe("من 3 ساعات");
    expect(agoOf("2026-12-26T15:00:00Z", NOW, "en")).toBe("1 day ago");
    expect([62, 9, 1, 0, -1, null].map((days) => certificateOf(days, "ar").text)).toEqual(["بعد 62 يوم", "بعد 9 أيام", "بعد يوم", "بتنتهي النهارده", "منتهية", "—"]);
    expect([62, 14, 13, 0, -1].map((days) => certificateOf(days, "en").tone)).toEqual(["ok", "ok", "warn", "bad", "bad"]);
    expect(specsOf({ vcpu: null, ram_mb: 1536, disk_gb: 40 })).toBe("1.5 GB · 40 GB");
  });
});
