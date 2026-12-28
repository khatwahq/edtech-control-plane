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
    expect(await screen.findByRole("heading", { name: "Business numbers", level: 1 })).toBeVisible(); // the sidebar no longer lists it: the command search does (shell.test)
    // the owner's one-line explanation of the page (F5b): it stays in the Workspace group
    expect(screen.getByText("Daily students, orders and sales per client, from each platform's reports")).toBeVisible();
    expect(screen.queryByRole("link", { name: "Servers" })).toBeNull();
    await user.click(await screen.findByRole("link", { name: "Client A" }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/clients/c1/business"));
    expect(await screen.findByRole("group", { name: "Total students: 1,200" })).toBeVisible();
    expect(screen.getByRole("group", { name: "Orders: 5" })).toHaveTextContent(/EGP 50\.50 earned.*EUR 147\.00 earned/); // each currency on its own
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
    await user.click(screen.getByRole("radio", { name: "12 months" }));
    const months = await screen.findByRole("figure", { name: "New registrations" });
    expect(within(months).getAllByRole("listitem")).toHaveLength(12);
    expect(within(months).getAllByRole("listitem")[11]).toHaveTextContent("44");
    expect(screen.getAllByText("No numbers in this period.").length).toBeGreaterThan(0);
  });

  it("says the latest day against Cairo's today with its date, and charts with unambiguous day and month labels", async () => {
    const user = userEvent.setup();
    renderApp("/clients/c1/business", meWith("clients.business_metrics"),
      serve({ ...BUSINESS, today: "2027-03-31" }));
    expect(await screen.findByRole("heading", { name: /^Yesterday/ })).toHaveTextContent("Yesterday · 30 Mar");
    const chart = await screen.findByRole("figure", { name: "New registrations" }, { timeout: 5000 });
    const items = within(chart).getAllByRole("listitem");
    expect(items[0]).toHaveTextContent("1 Mar no data");
    expect(items[29]).toHaveTextContent("30 Mar 7");
    await user.click(screen.getByRole("radio", { name: "12 months" }));
    const months = within(await screen.findByRole("figure", { name: "New registrations" }));
    expect(months.getAllByRole("listitem")[11]).toHaveTextContent("Dec 2026 44");
    expect(document.body.textContent).not.toMatch(/\d{1,2}\/\d{1,2}\/\d{2,4}/);
  });

  it("lists each client's last day with numbers as an exact day", async () => {
    renderApp("/business", meWith("clients.business_metrics"), serve());
    const time = (await screen.findByRole("link", { name: "Client A" })).closest("tr")!.querySelector("time")!;
    expect(time).toHaveAttribute("datetime", "2027-03-30");
    expect(time).toHaveTextContent("30 Mar 2027");
  });

  it("tells a day with no orders from a day whose orders were not measured", async () => {
    const days = DAYS.map((day, index) => (index === 27 ? { ...day, orders: [], orders_known: true } : index === 28 ? { ...day, orders: [], orders_known: false } : day));
    renderApp("/clients/c1/business", meWith("clients.business_metrics"), serve({ ...BUSINESS, days, latest: { ...BUSINESS.latest!, orders: [], orders_known: true } }));
    const items = within(await screen.findByRole("figure", { name: "Orders" })).getAllByRole("listitem");
    expect(items[27]).toHaveTextContent(/^28 Mar 0$/);
    expect(items[28]).toHaveTextContent("29 Mar no data");
    expect(screen.getByRole("group", { name: "Orders: 0" })).toBeVisible();
  });

  it("names the client as the page's title, with the way back to the list", async () => {
    renderApp("/clients/c1/business", meWith("clients.business_metrics"), serve());
    expect(await screen.findByRole("heading", { name: "Client A", level: 1 })).toBeVisible();
    expect(within(screen.getByRole("navigation", { name: "breadcrumb" })).getByRole("link", { name: "Business numbers" })).toHaveAttribute("href", "/business");
  });

  it.each(["/business", "/clients/c1/business"])("%s has no English sentence left in Arabic", async (path) => {
    renderApp(path, { ...meWith("clients.business_metrics"), language: "ar" }, serve());
    await screen.findAllByText("Client A");
    await screen.findByText(path === "/business" ? "آخر يوم فيه أرقام" : "التاريخ");
    const text = screen.getByRole("main").textContent ?? "";
    expect(text.replaceAll("Client A", "").match(/[A-Za-z']{3,} [A-Za-z']{2,}/g)).toBeNull();
  });

  it("says why there are no numbers yet", async () => {
    renderApp("/clients/c1/business", meWith("clients.business_metrics"), serve(NOTHING));
    expect(await screen.findByText("No business numbers yet")).toBeVisible();
    expect(screen.getByText(/has not reported numbers yet/)).toBeVisible();
  });

  it("says when the client has no business source server", async () => {
    renderApp("/clients/c1/business", meWith("clients.business_metrics"), serve({ ...NOTHING, source_set: false }));
    expect(await screen.findByText(/No server counts for this client yet/)).toBeVisible();
  });

  it("warns when the client has several servers in service and no business source, numbers or not", async () => {
    renderApp("/clients/c1/business", meWith("clients.business_metrics"), serve({ ...NOTHING, source_set: false, source_missing: true }));
    expect(await screen.findByText(/^No business source:/)).toBeVisible();
    expect(screen.getByText(/more than one server in service and none is chosen yet/)).toBeVisible();
  });

  it("keeps the warning above the numbers already recorded", async () => {
    renderApp("/clients/c1/business", meWith("clients.business_metrics"), serve({ ...BUSINESS, source_set: false, source_missing: true }));
    expect(await screen.findByText(/^No business source:/)).toBeVisible();
    expect(screen.getByRole("group", { name: "Total students: 1,200" })).toBeVisible();
  });

  it("shows no warning when a source is set", async () => {
    renderApp("/clients/c1/business", meWith("clients.business_metrics"), serve());
    await screen.findByRole("group", { name: "Total students: 1,200" });
    expect(screen.queryByText(/^No business source/)).toBeNull();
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

  it.each([
    ["7 days", "?period=7d"], ["30 days", "?period=30d"], ["This month", "?period=this_month"], ["Last month", "?period=last_month"],
    ["This year", "?period=this_year"], ["Lifetime", "?period=lifetime"],
  ])("the period filter: %s asks for %s, and the history follows the period", async (label, query) => {
    const user = userEvent.setup();
    const answer: ClientBusiness = { ...BUSINESS, days: DAYS.slice(-7), period: { name: "x", from: "2027-03-24", to: "2027-03-30" } };
    const { fetch } = renderApp("/clients/c1/business", meWith("clients.business_metrics"),
      (_request, url) => (url.pathname === "/api/clients/c1/business/" ? Response.json(url.search ? answer : BUSINESS) : undefined));
    expect(await screen.findByRole("radio", { name: "Last 30 days / 12 months" })).toBeChecked();
    expect(screen.getByRole("radio", { name: "12 months" })).toBeVisible();
    await user.click(within(screen.getByRole("radiogroup", { name: "Period" })).getByRole("radio", { name: label }));
    const chart = await screen.findByRole("figure", { name: "New registrations" }, { timeout: 5000 });
    await waitFor(() => expect(within(chart).getAllByRole("listitem")).toHaveLength(7));
    expect(requestsOf(fetch).filter((line) => line.includes("/business/"))).toEqual(["GET /api/clients/c1/business/", `GET /api/clients/c1/business/${query}`]);
    // the 30 days / 12 months switch is the default window's; a period replaces it
    expect(screen.queryByRole("radio", { name: "12 months" })).toBeNull();
    expect(screen.getByText("24 to 30 Mar 2027")).toBeVisible();
  });

  it("a period longer than 92 days answers months only: the charts show them", async () => {
    const user = userEvent.setup();
    const answer: ClientBusiness = { ...BUSINESS, days: [], period: { name: "lifetime", from: "2026-01-01", to: "2027-03-30" }, series_truncated: true };
    renderApp("/clients/c1/business", meWith("clients.business_metrics"),
      (_request, url) => (url.pathname === "/api/clients/c1/business/" ? Response.json(url.search ? answer : BUSINESS) : undefined));
    await user.click(await screen.findByRole("radio", { name: "Lifetime" }));
    const chart = await screen.findByRole("figure", { name: "New registrations" }, { timeout: 5000 });
    await waitFor(() => expect(within(chart).getAllByRole("listitem")).toHaveLength(12));
    expect(screen.getByText(/Only the newest 120 months are shown/)).toBeVisible();
  });

  it("keeps the period in the URL", async () => {
    const user = userEvent.setup();
    const { fetch, router } = renderApp("/clients/c1/business?period=custom&from=2026-03-01&to=2026-03-10", meWith("clients.business_metrics"), serve());
    expect(await screen.findByRole("radio", { name: "Custom" })).toBeChecked();
    await screen.findByRole("figure", { name: "New registrations" }, { timeout: 5000 });
    expect(requestsOf(fetch).filter((line) => line.includes("/business/"))).toEqual(["GET /api/clients/c1/business/?period=custom&from=2026-03-01&to=2026-03-10"]);
    await user.click(screen.getByRole("radio", { name: "30 days" }));
    expect(router.state.location.search).toBe("?period=30d");
  });
});
