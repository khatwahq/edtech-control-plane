import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { meWith, requestsOf } from "@/test/api";
import { renderApp } from "@/test/renderApp";

import type { BusinessDay, ClientBusiness } from "./businessApi";

const EMPTY_DAY = (day: string): BusinessDay => ({
  day, students_total: null, active_7d: null, active_30d: null, registrations: null, orders: [], watch_hours: null,
  exam_attempts: null, interactive_answers: null, daily_actions: null,
});
const TODAY: BusinessDay = {
  day: "2027-03-30", students_total: 1200, active_7d: 640, active_30d: 980, registrations: 7,
  orders: [{ currency: "EUR", count: 3, amount: 147 }, { currency: "EGP", count: 2, amount: 50.5 }],
  watch_hours: 310.5, exam_attempts: 85, interactive_answers: 1900, daily_actions: 12000,
};
const DAYS = [...Array.from({ length: 29 }, (_, i) => EMPTY_DAY(`2027-03-${String(i + 1).padStart(2, "0")}`)), TODAY];
const EMPTY_MONTH = {
  students_total: null, active_7d: null, active_30d: null, registrations: null, orders: [], watch_hours: null,
  exam_attempts: null, interactive_answers: null, daily_actions: null,
};
const MONTHS = Array.from({ length: 12 }, (_, i) => ({
  ...EMPTY_MONTH, month: `2026-${String(i + 1).padStart(2, "0")}`, days: i === 11 ? 1 : 0,
  ...(i === 11 ? { registrations: 44 } : {}),
}));
const BUSINESS: ClientBusiness = {
  client: { id: "c1", name: "Client A", status: "active" }, source_set: true, today: "2027-03-30",
  latest: { ...TODAY, sampled_at: "2027-03-30T10:00:00Z" }, days: DAYS, months: MONTHS,
};
const NOTHING: ClientBusiness = { ...BUSINESS, latest: null, days: DAYS.map((d) => EMPTY_DAY(d.day)), months: MONTHS.map((m) => ({ ...m, registrations: null, days: 0 })) };

function serve(business: ClientBusiness = BUSINESS) {
  return (_request: Request, url: URL) => {
    if (url.pathname === "/api/business/clients/") {
      return Response.json({ results: [{ id: "c1", name: "Client A", status: "active", latest_day: "2027-03-30" }], truncated: false });
    }
    if (url.pathname === "/api/clients/c1/business/") return Response.json(business);
    return undefined;
  };
}

describe("Business numbers", () => {
  it("a business role opens the list and a client's page without any server access", async () => {
    const user = userEvent.setup();
    const { fetch, router } = renderApp("/business", meWith("clients.business_metrics"), serve());
    expect(await screen.findByRole("link", { name: "Business numbers" })).toBeInTheDocument();
    // the owner's one-line explanation of the page (F5b): it stays under Business, not Finance
    expect(screen.getByRole("heading", { name: "Business numbers", level: 2 }).closest("section"))
      .toHaveTextContent("Daily students, orders and sales per client, from each platform's reports");
    expect(within(screen.getByRole("region", { name: "Business" })).getByRole("link", { name: "Business numbers" })).toBeVisible();
    expect(screen.queryByRole("link", { name: "Servers" })).toBeNull();
    await user.click(await screen.findByRole("link", { name: "Client A" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/clients/c1/business"));
    expect(await screen.findByRole("group", { name: "Total students: 1,200" })).toBeVisible();
    expect(screen.getByRole("group", { name: "Orders: 5" })).toHaveTextContent("3 · 147.00 EUR; 2 · 50.50 EGP");
    expect(screen.getByRole("group", { name: "Watch hours: 310.5" })).toBeVisible();
    expect(requestsOf(fetch).filter((line) => line.includes("/api/servers"))).toEqual([]);
  });

  it("draws the 30-day and 12-month charts, with no bar where there is no number", async () => {
    const user = userEvent.setup();
    renderApp("/clients/c1/business", meWith("clients.business_metrics"), serve());
    const chart = await screen.findByRole("figure", { name: "New registrations" }, { timeout: 5000 });
    const items = within(chart).getAllByRole("listitem");
    expect(items).toHaveLength(30);
    expect(items[0]).toHaveTextContent("no data");
    expect(items[29]).toHaveTextContent("7");
    await user.click(screen.getByRole("tab", { name: "12 months" }));
    const months = await screen.findByRole("figure", { name: "New registrations" });
    expect(within(months).getAllByRole("listitem")).toHaveLength(12);
    expect(within(months).getAllByRole("listitem")[11]).toHaveTextContent("44");
    expect(screen.getAllByText("No numbers in this period.").length).toBeGreaterThan(0);
  });

  it("shows the days relative to Cairo's today with the exact day on focus, and charts with unambiguous day and month labels", async () => {
    const user = userEvent.setup();
    renderApp("/clients/c1/business", meWith("clients.business_metrics"),
      serve({ ...BUSINESS, today: "2027-03-31" }));
    const heading = await screen.findByRole("heading", { name: /Latest day/ });
    expect(heading).toHaveTextContent("Latest day: yesterday");
    const day = within(heading).getByText("yesterday");
    expect(day).toHaveAttribute("datetime", "2027-03-30");
    day.focus();
    expect(await screen.findByRole("tooltip")).toHaveTextContent("30 Mar 2027");
    await user.keyboard("{Escape}");
    const chart = await screen.findByRole("figure", { name: "New registrations" }, { timeout: 5000 });
    const items = within(chart).getAllByRole("listitem");
    expect(items[0]).toHaveTextContent("1 Mar no data");
    expect(items[29]).toHaveTextContent("30 Mar 7");
    await user.click(screen.getByRole("tab", { name: "12 months" }));
    const months = within(await screen.findByRole("figure", { name: "New registrations" }));
    expect(months.getAllByRole("listitem")[11]).toHaveTextContent("Dec 2026 44");
    expect(document.body.textContent).not.toMatch(/\d{1,2}\/\d{1,2}\/\d{2,4}/);
  });

  it("lists each client's last day with numbers as an exact day on focus", async () => {
    renderApp("/business", meWith("clients.business_metrics"), serve());
    const cell = (await screen.findByRole("link", { name: "Client A" })).closest("tr")!;
    const time = cell.querySelector("time")!;
    expect(time).toHaveAttribute("datetime", "2027-03-30");
    time.focus();
    expect(await screen.findByRole("tooltip")).toHaveTextContent("30 Mar 2027");
  });

  it("has the large page banner with the building image, like every other page", async () => {
    renderApp("/business", meWith("clients.business_metrics"), serve());
    const banner = (await screen.findByRole("heading", { name: "Business numbers", level: 2 })).closest("section");
    expect(banner).not.toHaveAttribute("data-variant");
    // the usual height at least; it grows to fit the subtitle on a narrow screen
    expect(banner).toHaveClass("min-h-32");
    expect(banner!.querySelector("img")).not.toBeNull();
  });

  it.each(["/business", "/clients/c1/business"])("%s sits in the page container of the other pages, not to the screen edge", async (path) => {
    renderApp(path, meWith("clients.business_metrics"), serve());
    const banner = (await screen.findByRole("heading", { name: /Business numbers|Client A: business/, level: 2 })).closest("section")!;
    // the same container as the clients, servers and fleet status pages: full width with the CRM's 1rem side padding
    expect(banner.parentElement).toHaveClass("container", "min-w-0");
    expect(await screen.findByRole("link", { name: path === "/business" ? "Client A" : "All clients" })).toBeVisible();
    expect(banner.parentElement!.querySelector(".container")).toBeNull();
  });

  it("says why there are no numbers yet", async () => {
    renderApp("/clients/c1/business", meWith("clients.business_metrics"), serve(NOTHING));
    expect(await screen.findByText("No business numbers yet")).toBeVisible();
    expect(screen.getByText(/has not reported business numbers yet/)).toBeVisible();
  });

  it("says when the client has no business source server", async () => {
    renderApp("/clients/c1/business", meWith("clients.business_metrics"), serve({ ...NOTHING, source_set: false }));
    expect(await screen.findByText(/No server counts for this client yet/)).toBeVisible();
  });

  it("warns when the client has several servers in service and no business source, numbers or not", async () => {
    renderApp("/clients/c1/business", meWith("clients.business_metrics"), serve({ ...NOTHING, source_set: false, source_missing: true }));
    expect(await screen.findByText("No business source.")).toBeVisible();
    expect(screen.getByText(/more than one server in service and none is chosen yet/)).toBeVisible();
  });

  it("keeps the warning above the numbers already recorded", async () => {
    renderApp("/clients/c1/business", meWith("clients.business_metrics"), serve({ ...BUSINESS, source_set: false, source_missing: true }));
    expect(await screen.findByText("No business source.")).toBeVisible();
    expect(screen.getByRole("group", { name: "Total students: 1,200" })).toBeVisible();
  });

  it("shows no warning when a source is set", async () => {
    renderApp("/clients/c1/business", meWith("clients.business_metrics"), serve());
    await screen.findByRole("group", { name: "Total students: 1,200" });
    expect(screen.queryByText("No business source.")).toBeNull();
  });

  it("is closed to a server and client reader without the permission, and requests nothing", async () => {
    const me = meWith("servers.view", "servers.manage", "clients.view", "clients.manage");
    const { fetch } = renderApp("/clients/c1/business", me, serve());
    expect(await screen.findByText("You don't have access to this page")).toBeVisible();
    expect(screen.queryByRole("link", { name: "Business numbers" })).toBeNull();
    expect(requestsOf(fetch).filter((line) => line.includes("business"))).toEqual([]);
  });

  it("offers nothing to download, copy or print", async () => {
    renderApp("/clients/c1/business", meWith("clients.business_metrics"), serve());
    await screen.findByRole("group", { name: "Total students: 1,200" });
    expect(screen.queryByRole("button", { name: /export|download|copy|print|csv/i })).toBeNull();
    expect(screen.queryByRole("link", { name: /export|download|csv/i })).toBeNull();
  });
});
