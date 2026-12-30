import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { meWith } from "@/test/api";
import { fleetRow, fleetStatus, NOW } from "@/test/fixtures/status";
import { renderApp } from "@/test/renderApp";

const ROWS = [
  fleetRow({
    id: "s2", label: "web-2", state: "down", worst: 2, alerts: { critical: 1, warning: 2, info: 0 }, cpu_pct: 97, report_fresh: false,
    last_report_at: new Date(Date.parse(NOW) - 12 * 60_000).toISOString(),
  }),
  fleetRow(),
];

function serve(costs = false, rows = ROWS) {
  return (_request: Request, url: URL) => {
    if (url.pathname !== "/api/monitoring/fleet/") return undefined;
    const state = url.searchParams.get("state");
    return Response.json(fleetStatus(state ? rows.filter((row) => row.state === state) : rows, costs));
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
    expect(within(rows[0]).getByText("Critical").closest("[data-severity]")).toHaveAttribute("data-severity", "critical");
    expect(within(rows[0]).getByText("1 critical · 2 warning")).toBeInTheDocument();
    expect(within(rows[0]).getByText("stale")).toBeInTheDocument();
    expect(within(rows[1]).getByText("Up")).toBeInTheDocument();
    expect(within(rows[1]).getByText("None")).toBeInTheDocument();
    expect(within(rows[0]).getByRole("link")).toHaveAttribute("href", "/fleet/servers/s2/status");
    expect(screen.getByText("Servers watched")).toBeInTheDocument();
    expect(screen.getByText("Renewing within 14 days")).toBeInTheDocument();
  });

  it("filters by state through the URL, and clears the filters", async () => {
    const user = userEvent.setup();
    const { fetch, router } = renderApp("/fleet/status", meWith("servers.view"), serve());
    await screen.findByRole("table", { name: "Fleet status" });
    await user.click(screen.getByRole("combobox", { name: "Reachability" }));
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
    expect(screen.queryByText("EUR 26.99")).toBeNull();
    expect(screen.queryByLabelText("Monthly cost by currency")).toBeNull();
  });

  it("shows the monthly cost column to a holder of servers.costs", async () => {
    renderApp("/fleet/status", meWith("servers.view", "servers.costs"), serve(true));
    expect(await screen.findByRole("columnheader", { name: "Monthly cost" })).toBeInTheDocument();
    expect(screen.getAllByText("EUR 26.99")).toHaveLength(2);
    expect(screen.getByLabelText("Monthly cost by currency")).toHaveTextContent("EUR 53.98");
  });

  it("shows each cost with its currency, the period it is billed in, and one subtotal per currency, never a converted total", async () => {
    const rows = [
      fleetRow({ id: "s1", label: "web-1", monthly_cost: { amount: "45.00", currency: "USD", period: "year", billed: "540.00" } }),
      fleetRow({ id: "s2", label: "web-2", monthly_cost: { amount: "1075.10", currency: "USD", period: "month", billed: "1075.10" } }),
      fleetRow({ id: "s3", label: "web-3", monthly_cost: { amount: "26.99", currency: "EUR", period: "month", billed: "26.99" } }),
      fleetRow({ id: "s4", label: "web-4", monthly_cost: null }),
    ];
    renderApp("/fleet/status", meWith("servers.view", "servers.costs"), serve(true, rows));
    const table = within(await screen.findByRole("table", { name: "Fleet status" }));
    const [, yearly, monthly, euro, none] = table.getAllByRole("row") as HTMLElement[];
    expect(within(yearly!).getByText("USD 45.00")).toBeInTheDocument();
    expect(within(yearly!).getByText(/^billed yearly:/)).toHaveTextContent("billed yearly: USD 540.00");
    expect(within(monthly!).getByText("USD 1,075.10")).toBeInTheDocument();
    expect(within(monthly!).queryByText(/billed/)).toBeNull();
    expect(within(euro!).getByText("EUR 26.99")).toBeInTheDocument();
    expect(within(none!).getAllByText("—").length).toBeGreaterThan(0);
    // the subtotals add the decimal strings exactly, per currency, sorted by currency
    expect(screen.getByLabelText("Monthly cost by currency")).toHaveTextContent(
      "Monthly cost of these servers, by currency (not converted):EUR 26.99 · USD 1,120.10");
  });

  it("dims the last values of a server that is down or silent, and says how old they are", async () => {
    const rows = [
      ...ROWS,
      fleetRow({ id: "s3", label: "web-3", state: "silent", last_report_at: new Date(Date.parse(NOW) - 30 * 60_000).toISOString(), report_fresh: false, p95_ms: null }),
    ];
    renderApp("/fleet/status", meWith("servers.view"), serve(false, rows));
    const table = within(await screen.findByRole("table", { name: "Fleet status" }));
    const [, down, up, silent] = table.getAllByRole("row") as HTMLElement[];
    expect(down).toHaveAttribute("data-stale", "true");
    // CPU, memory, disk and p95, each dimmed, without its level colour, and with its age
    const old = down!.querySelectorAll("[data-stale]");
    expect(old).toHaveLength(4);
    for (const cell of old) {
      expect(cell).toHaveTextContent(/as of 12 min ago$/);
      // the line may wrap, so every column fits a 1440 px screen; the age itself never breaks
      expect(cell.lastElementChild).toHaveTextContent(/^as of 12 min ago$/);
      expect(cell.lastElementChild).not.toHaveClass("whitespace-nowrap");
      expect(cell.parentElement).not.toHaveClass("max-w-[4.5rem]");
      expect(cell.firstElementChild).toHaveClass("text-t3");
      expect(cell.firstElementChild).not.toHaveClass("text-bad");
    }
    expect(within(down!).getByText("97 %")).toBeInTheDocument();
    // a silent server's p95 was never measured: "—" needs no age
    expect(silent!.querySelectorAll("[data-stale]")).toHaveLength(3);
    expect(within(silent!).getAllByText("30 min ago")).toHaveLength(4);
    expect(up).not.toHaveAttribute("data-stale");
    expect(up!.querySelectorAll("[data-stale]")).toHaveLength(0);
  });

  it("shows a server that answers but has a critical alert as Up with a Critical worst alert, never as fine", async () => {
    const rows = [fleetRow({ alerts: { critical: 1, warning: 0, info: 0 }, worst: 3 })];
    renderApp("/fleet/status", meWith("servers.view"), serve(false, rows));
    const table = within(await screen.findByRole("table", { name: "Fleet status" }));
    expect(table.getAllByRole("columnheader").map((cell) => cell.textContent).slice(0, 3)).toEqual(["Server", "Worst alert", "Reachability"]);
    const [, row] = table.getAllByRole("row") as HTMLElement[];
    expect(within(row!).getByText("Up")).toBeInTheDocument();
    expect(within(row!).getByText("Critical").closest("[data-severity]")).toHaveAttribute("data-severity", "critical");
    expect(within(row!).getByText("1 critical")).toBeInTheDocument();
    expect(within(row!).queryByText("Healthy")).toBeNull();
  });

  it("shows the last report relative, with the exact Cairo time on hover and on keyboard focus", async () => {
    const user = userEvent.setup();
    renderApp("/fleet/status", meWith("servers.view"), serve());
    const table = within(await screen.findByRole("table", { name: "Fleet status" }));
    const time = table.getByText("1 min ago");
    expect(time.tagName).toBe("TIME");
    expect(time).toHaveAttribute("dateTime", "2026-12-07T09:59:00.000Z");
    time.focus();
    expect(time).toHaveFocus();
    // 09:59 UTC is 11:59 in Cairo (UTC+2 in December), whatever the browser's own zone
    expect(await screen.findByRole("tooltip")).toHaveTextContent("7 Dec 2026, 11:59 Cairo time");
    await user.keyboard("{Escape}");
  });

  it("has no English sentence left in Arabic, and every heading starts where its values start", async () => {
    const rows = [...ROWS, fleetRow({ id: "s4", label: "web-4", features_days_left: 4 }), fleetRow({ id: "s3", label: "web-3", client_name: null, stage: null, features_days_left: -2, monthly_cost: { amount: "45.00", currency: "USD", period: "year", billed: "540.00" } })];
    renderApp("/fleet/status", { ...meWith("servers.view", "servers.costs"), language: "ar" }, serve(true, rows));
    const table = await screen.findByRole("table", { name: "حالة السيرفرات" });
    const text = (screen.getByRole("main").textContent ?? "").replaceAll(/Client [AB]|Provider [XY]/g, "");
    expect(text.match(/[A-Za-z']{3,} [A-Za-z']{2,}/g)).toBeNull();
    expect(within(table).getByText("ملف المزايا: مدته خلصت")).toBeVisible();
    expect(within(table).getByText("ملف المزايا: باقي 4 أيام")).toBeVisible();
    for (const cell of table.querySelectorAll("th, td")) expect(cell).toHaveClass("text-start");
  });

  it("never cuts a column: every column, the table alone scrolling sideways inside its card, the filters and cost line outside", async () => {
    renderApp("/fleet/status", meWith("servers.view", "servers.costs"), serve(true));
    const table = await screen.findByRole("table", { name: "Fleet status" });
    expect(within(table).getAllByRole("columnheader").map((cell) => cell.textContent)).toEqual([
      "Server", "Worst alert", "Reachability", "CPU", "Memory", "Disk", "p95", "Uptime 30 d", "Version", "Reported", "Monthly cost"]);
    const scroller = screen.getByRole("region", { name: "Fleet status table, scrolls sideways" });
    expect(scroller).toContainElement(table);
    expect(scroller).toHaveClass("overflow-x-auto", "scroll-x-visible");
    // reachable from the keyboard, so the hidden columns can be scrolled to without a mouse
    expect(scroller).toHaveAttribute("tabIndex", "0");
    // the table's own wrapper does not clip it a second time
    expect(table.parentElement).not.toHaveClass("overflow-auto");
    expect(scroller.parentElement).toHaveClass("scroll-x-frame");
    expect(scroller).not.toContainElement(screen.getByLabelText("Monthly cost by currency"));
    expect(scroller).not.toContainElement(screen.getByRole("combobox", { name: "Reachability" }));
  });

  it("says the stage and the cost in Arabic", async () => {
    const rows = [
      fleetRow({ id: "s1", label: "web-1", stage: "live", monthly_cost: { amount: "45.00", currency: "USD", period: "year", billed: "540.00" } }),
      fleetRow({ id: "s2", label: "web-2", stage: "uat", monthly_cost: { amount: "26.99", currency: "EUR", period: "month", billed: "26.99" } }),
    ];
    renderApp("/fleet/status", { ...meWith("servers.view", "servers.costs"), language: "ar" }, serve(true, rows));
    const table = await screen.findByRole("table", { name: "حالة السيرفرات" });
    const plain = (element: Element) => element.textContent!.replaceAll(/[\u2066-\u2069]/g, "");
    const [live, uat] = within(table).getAllByRole("row").slice(1).map(plain);
    expect(live).toContain("لايف");
    expect(live).toMatch(/45\.00 دولار.*540\.00 دولار/);
    expect(uat).toContain("تجربة");
    expect(uat).toContain("26.99 يورو");
    const total = plain(screen.getByLabelText("التكلفة الشهرية بكل عملة"));
    expect(total).toContain("26.99 يورو · 45.00 دولار");
    expect(plain(table) + total).not.toMatch(/Live|UAT|USD|EUR/);
  });

  it("keeps the dot before the stage and the provider on their own line", async () => {
    renderApp("/fleet/status", { ...meWith("servers.view"), language: "ar" }, serve(false, [fleetRow({ stage: "live", provider: "Provider X" })]));
    const table = await screen.findByRole("table", { name: "حالة السيرفرات" });
    expect(within(table).getByText("Provider X").parentElement).toHaveClass("whitespace-nowrap");
    expect(within(table).getByText("Provider X").parentElement).toHaveTextContent("· Provider X");
    expect(within(table).getByText("· لايف")).toHaveClass("whitespace-nowrap");
  });

  it("on a phone every value is on the server's card under its column's name, in Arabic too", async () => {
    renderApp("/fleet/status", { ...meWith("servers.view", "servers.costs"), language: "ar" }, serve(true));
    const table = await screen.findByRole("table", { name: "حالة السيرفرات" });
    const heads = within(table).getAllByRole("columnheader").map((cell) => cell.textContent);
    expect(heads).toHaveLength(11);
    for (const row of within(table).getAllByRole("row").slice(1)) {
      expect(within(row).getAllByRole("cell").map((cell) => cell.getAttribute("data-label"))).toEqual(heads);
    }
    // the cards and their labels are for phones alone; the wide table keeps its least width from 760px
    expect(table).toHaveClass("max-[760px]:[&_tbody_tr]:grid", "max-[760px]:[&_td[data-label]]:before:content-[attr(data-label)]", "min-[760px]:min-w-[1060px]!");
    expect(table).not.toHaveClass("min-w-[1060px]!");
  });

  it("marks the side of the table that hides columns, and follows the scroll", async () => {
    renderApp("/fleet/status", meWith("servers.view"), serve());
    await screen.findByRole("table", { name: "Fleet status" });
    const scroller = screen.getByRole("region", { name: "Fleet status table, scrolls sideways" });
    const frame = scroller.parentElement!;
    // jsdom lays nothing out: everything fits, so no side is marked
    expect(frame).not.toHaveAttribute("data-more-right");
    expect(frame).not.toHaveAttribute("data-more-left");
    Object.defineProperty(scroller, "scrollWidth", { configurable: true, value: 1400 });
    Object.defineProperty(scroller, "clientWidth", { configurable: true, value: 1150 });
    fireEvent.scroll(scroller);
    await waitFor(() => expect(frame).toHaveAttribute("data-more-right", "true"));
    expect(frame).not.toHaveAttribute("data-more-left");
    scroller.scrollLeft = 250;
    fireEvent.scroll(scroller);
    await waitFor(() => expect(frame).toHaveAttribute("data-more-left", "true"));
    expect(frame).not.toHaveAttribute("data-more-right");
  });

  it("lets the features line and the billed line wrap, so the last columns stay on the screen", async () => {
    const rows = [fleetRow({ features_days_left: 209, monthly_cost: { amount: "45.00", currency: "USD", period: "year", billed: "540.00" } })];
    renderApp("/fleet/status", meWith("servers.view", "servers.costs"), serve(true, rows));
    const table = within(await screen.findByRole("table", { name: "Fleet status" }));
    expect(table.getByText("features: 209 days left")).not.toHaveClass("whitespace-nowrap");
    expect(table.getByText("features: 209 days left")).not.toHaveClass("max-w-[5.5rem]");
    expect(table.getByText(/^billed yearly:/)).toHaveClass("max-w-[6rem]");
    expect(table.getByText(/^billed yearly:/)).not.toHaveClass("whitespace-nowrap");
  });

  it("says so when no server matches the filters", async () => {
    renderApp("/fleet/status?state=silent", meWith("servers.view"), serve());
    expect(await screen.findByText("No server matches these filters")).toBeInTheDocument();
  });

  it("is found by the command search for server readers (the sidebar lists Servers and Deployments only)", async () => {
    renderApp("/fleet/status", meWith("servers.view"), serve());
    await screen.findByRole("navigation", { name: "Main" });
    await userEvent.setup().keyboard("{Control>}k{/Control}");
    expect(within(await screen.findByRole("listbox")).getByText("Fleet status")).toBeVisible();
  });

  it("is hidden from the menu and closed to users who cannot read servers", async () => {
    renderApp("/fleet/status", meWith("alerts.view"), serve());
    expect(await screen.findByText("You don't have access to this page")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Fleet status" })).toBeNull();
  });
});
