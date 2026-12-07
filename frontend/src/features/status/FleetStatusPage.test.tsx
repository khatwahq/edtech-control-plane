import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { meWith } from "@/test/api";
import { fleetRow, fleetStatus } from "@/test/fixtures/status";
import { renderApp } from "@/test/renderApp";

const ROWS = [
  fleetRow({ id: "s2", label: "web-2", state: "down", worst: 2, alerts: { critical: 1, warning: 2, info: 0 }, cpu_pct: 97, report_fresh: false }),
  fleetRow(),
];

function serve(costs = false) {
  return (_request: Request, url: URL) => {
    if (url.pathname !== "/api/monitoring/fleet/") return undefined;
    const state = url.searchParams.get("state");
    return Response.json(fleetStatus(state ? ROWS.filter((row) => row.state === state) : ROWS, costs));
  };
}

const fleetCalls = (fetch: { mock: { calls: unknown[][] } }) =>
  fetch.mock.calls.map(([request]) => new URL((request as Request).url)).filter((url) => url.pathname === "/api/monitoring/fleet/");

describe("Fleet status page", () => {
  it("lists one row per server in the order the server sends (worst first), with stat cards", async () => {
    renderApp("/fleet/status", meWith("servers.view"), serve());
    const table = within(await screen.findByRole("table", { name: "Fleet status" }));
    const [, first, second] = table.getAllByRole("row") as [HTMLElement, HTMLElement, HTMLElement];
    const rows: [HTMLElement, HTMLElement] = [first, second];
    expect(rows.map((row) => within(row).getByRole("link").textContent)).toEqual(["web-2", "web-1"]);
    expect(within(rows[0]).getByText("Down")).toBeInTheDocument();
    expect(within(rows[0]).getByText("1 critical")).toBeInTheDocument();
    expect(within(rows[0]).getByText("stale")).toBeInTheDocument();
    expect(within(rows[1]).getByText("Healthy")).toBeInTheDocument();
    expect(within(rows[0]).getByRole("link")).toHaveAttribute("href", "/fleet/servers/s2/status");
    expect(screen.getByText("Servers watched")).toBeInTheDocument();
    expect(screen.getByText("Renewing within 14 days")).toBeInTheDocument();
  });

  it("filters by state through the URL, and clears the filters", async () => {
    const user = userEvent.setup();
    const { fetch, router } = renderApp("/fleet/status", meWith("servers.view"), serve());
    await screen.findByRole("table", { name: "Fleet status" });
    await user.click(screen.getByRole("combobox", { name: "State" }));
    await user.click(await screen.findByRole("option", { name: "Down" }));
    await waitFor(() => expect(router.state.location.search).toBe("?state=down"));
    await waitFor(() => expect(fleetCalls(fetch).at(-1)!.searchParams.get("state")).toBe("down"));
    await waitFor(() => expect(screen.getAllByRole("row")).toHaveLength(2));
    await user.click(screen.getByRole("button", { name: "Clear filters" }));
    await waitFor(() => expect(router.state.location.search).toBe(""));
  });

  it("filters by client and provider from the lists the server sends", async () => {
    const { fetch } = renderApp("/fleet/status?client=c2&provider=Provider+Y", meWith("servers.view"), serve());
    await screen.findByRole("table", { name: "Fleet status" });
    const asked = fleetCalls(fetch).at(-1)!;
    expect(asked.searchParams.get("client")).toBe("c2");
    expect(asked.searchParams.get("provider")).toBe("Provider Y");
    expect(asked.searchParams.has("state")).toBe(false);
  });

  it("shows the monthly cost only to a holder of servers.costs", async () => {
    renderApp("/fleet/status", meWith("servers.view"), serve(true));
    await screen.findByRole("table", { name: "Fleet status" });
    expect(screen.queryByRole("columnheader", { name: "Monthly cost" })).toBeNull();
    expect(screen.queryByText("26.99 EUR")).toBeNull();
  });

  it("shows the monthly cost column to a holder of servers.costs", async () => {
    renderApp("/fleet/status", meWith("servers.view", "servers.costs"), serve(true));
    expect(await screen.findByRole("columnheader", { name: "Monthly cost" })).toBeInTheDocument();
    expect(screen.getAllByText("26.99 EUR")).toHaveLength(2);
  });

  it("says so when no server matches the filters", async () => {
    renderApp("/fleet/status?state=silent", meWith("servers.view"), serve());
    expect(await screen.findByText("No server matches these filters")).toBeInTheDocument();
  });

  it("is in the Operations menu for server readers only", async () => {
    renderApp("/fleet/status", meWith("servers.view"), serve());
    expect(await screen.findByRole("link", { name: "Fleet status" })).toHaveAttribute("href", "/fleet/status");
  });

  it("is hidden from the menu and closed to users who cannot read servers", async () => {
    renderApp("/fleet/status", meWith("alerts.view"), serve());
    expect(await screen.findByText("You don't have access to this page")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Fleet status" })).toBeNull();
  });
});
