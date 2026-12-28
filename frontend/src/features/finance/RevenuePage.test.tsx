import { screen, within } from "@testing-library/react";

import userEvent from "@testing-library/user-event";

import { chooseDay, meWith, requestsOf } from "@/test/api";
import { readSources } from "@/test/files";
import { renderApp } from "@/test/renderApp";

import type { Amount, Revenue } from "./financeApi";

// Made-up amounts in the test currencies XXX and XTS.
const MONTHS = ["2025-12", "2026-01", "2026-02", "2026-03", "2026-04", "2026-05", "2026-06", "2026-07", "2026-08", "2026-09", "2026-10", "2026-11"];
const xxx = (amount_minor: number): Amount => ({ currency: "XXX", amount_minor, exponent: 2 });
const xts = (amount_minor: number): Amount => ({ currency: "XTS", amount_minor, exponent: 2 });

/** What the API answers a reader WITHOUT servers.costs: no cost, margin or provider field at all. */
const REVENUE_ONLY: Revenue = {
  months: MONTHS,
  columns: ["revenue"],
  payments_linked: false,
  clients: [
    {
      client: { id: "c1", name: "Client A" },
      months: MONTHS.map((month, index) => ({ month, revenue: index === 11 ? [xxx(150_000), xts(500)] : index === 10 ? [xxx(-2_500)] : [] })),
      revenue_total: [xxx(147_500), xts(500)],
    },
  ],
  fleet: { revenue: MONTHS.map((month, index) => ({ month, amounts: index === 11 ? [xxx(150_000), xts(500)] : index === 10 ? [xxx(-2_500)] : [] })) },
};

/** The same with servers.costs: cost, margin (one converted, one without a rate), providers and the unassigned row. */
const WITH_COSTS: Revenue = {
  ...REVENUE_ONLY,
  columns: ["revenue", "cost", "margin"],
  clients: [
    {
      client: { id: "c1", name: "Client A" },
      months: MONTHS.map((month, index) => ({
        month,
        revenue: index === 11 ? [xxx(150_000)] : index === 10 ? [xxx(40_000)] : [],
        cost: index >= 10 ? [xts(1_000)] : [],
        margin: index === 11
          ? { state: "ok", currency: "XXX", amount_minor: 100_000, cost_minor: 50_000, converted: true }
          : index === 10 ? { state: "no_rate", currency: "XXX", missing: ["XTS"] } : null,
      })),
      revenue_total: [xxx(190_000)],
      cost_total: [xts(2_000)],
    },
    {
      client: null,
      months: MONTHS.map((month, index) => ({
        month, revenue: [], cost: index === 11 ? [xts(700)] : [],
        margin: index === 11 ? { state: "ok", currency: "XTS", amount_minor: -700, cost_minor: 700, converted: false } : null,
      })),
      revenue_total: [],
      cost_total: [xts(700)],
    },
  ],
  fleet: {
    revenue: MONTHS.map((month, index) => ({ month, amounts: index === 11 ? [xxx(150_000)] : index === 10 ? [xxx(40_000)] : [] })),
    cost: MONTHS.map((month, index) => ({ month, amounts: index === 11 ? [xts(1_700)] : index === 10 ? [xts(1_000)] : [] })),
  },
  providers: [
    { provider: "Provider A", months: MONTHS.map((month, index) => ({ month, amounts: index >= 10 ? [xts(1_000)] : [] })), total: [xts(2_000)] },
    { provider: "Provider B", months: MONTHS.map((month, index) => ({ month, amounts: index === 11 ? [xts(700)] : [] })), total: [xts(700)] },
  ],
};

function serve(body: Revenue) {
  return (_request: Request, url: URL) => (url.pathname === "/api/finance/revenue/" ? Response.json(body) : undefined);
}

describe("the revenue dashboard", () => {
  it.each([
    [[]],
    [["finance.revenue"]],
    [["clients.business_metrics"]],
    [["finance.revenue", "servers.costs"]],
    [["clients.business_metrics", "servers.costs", "finance.view", "finance.manage"]],
  ])("without finance.revenue AND clients.business_metrics (%j): no nav item, the page is refused and nothing is asked", async (keys) => {
    const { fetch } = renderApp("/finance/revenue/by-month", meWith(...keys), serve(WITH_COSTS));
    expect(await screen.findByText("You don't have access to this page")).toBeVisible();
    expect(screen.queryByRole("link", { name: "Revenue" })).toBeNull();
    expect(requestsOf(fetch).filter((line) => line.includes("/api/finance/"))).toEqual([]);
  });

  it("shows revenue only, each currency apart, without cost or margin, and says paid / outstanding is not available", async () => {
    const { fetch } = renderApp("/finance/revenue/by-month", meWith("finance.revenue", "clients.business_metrics"), serve(REVENUE_ONLY));
    const table = await screen.findByRole("table", { name: "Revenue per client and month" });
    expect(within(table).getAllByRole("columnheader").map((cell) => cell.textContent)).toEqual(
      ["Client", "Dec 2025", "Jan 2026", "Feb 2026", "Mar 2026", "Apr 2026", "May 2026", "Jun 2026", "Jul 2026", "Aug 2026", "Sep 2026", "Oct 2026", "Nov 2026", "Total revenue"],
    );
    const row = within(table).getByRole("row", { name: /Client A/ });
    expect(row).toHaveTextContent("XXX 1,500.00XTS 5.00"); // two currencies, never added
    expect(row).toHaveTextContent("XXX -25.00"); // credit notes above a month's invoices
    expect(row).toHaveTextContent("XXX 1,475.00");
    const page = screen.getByRole("heading", { name: "Revenue per month", level: 1 }).closest(".container")!;
    expect(page).not.toHaveTextContent(/cost|margin|no rate|provider/i);
    expect(screen.getByText(/Paid and outstanding show here once payments are linked to invoices\./)).toBeVisible();
    expect(screen.getByRole("group", { name: "Revenue, 12 months (XXX): XXX 1,475.00" })).toBeVisible();
    expect(screen.getByRole("group", { name: "Revenue, 12 months (XTS): XTS 5.00" })).toBeVisible();
    // charts drawn in the page, one per currency
    expect(await screen.findByRole("figure", { name: "Revenue per month (XXX)" })).toBeVisible();
    expect(screen.getByRole("figure", { name: "Revenue per month (XTS)" })).toBeVisible();
    // no link to the rates for someone who cannot read them
    expect(within(page as HTMLElement).queryByRole("link", { name: "Exchange rates" })).toBeNull();
    expect(requestsOf(fetch).filter((line) => line.includes("/api/finance/"))).toEqual(["GET /api/finance/revenue/"]);
  });

  it("with servers.costs shows cost, margin, the converted mark, no rate, the unassigned row and the providers", async () => {
    renderApp("/finance/revenue/by-month", meWith("finance.revenue", "clients.business_metrics", "servers.costs", "finance.view"), serve(WITH_COSTS));
    const table = await screen.findByRole("table", { name: "Revenue per client and month" });
    expect(within(table).getAllByRole("columnheader").at(-1)).toHaveTextContent("Total cost");
    const client = within(table).getByRole("row", { name: /Client A/ });
    expect(client).toHaveTextContent("XXX 1,000.00 *");
    expect(within(client).getByText("No rate (XTS)")).toHaveAttribute("title", "No XTS to XXX rate entered for this month");
    const unassigned = within(table).getByRole("row", { name: /Unassigned servers/ });
    expect(unassigned).toHaveTextContent("XTS 7.00");
    expect(unassigned).toHaveTextContent("XTS -7.00");
    const providers = screen.getByRole("table", { name: "Server cost per provider" });
    expect(within(providers).getAllByRole("row").slice(1).map((row) => row.firstChild?.textContent)).toEqual(["Provider A", "Provider B"]);
    expect(screen.getByRole("group", { name: "Server cost, 12 months (XTS): XTS 27.00" })).toBeVisible();
    expect(await screen.findByRole("figure", { name: "Server cost per month by provider (XTS)" })).toHaveTextContent("Provider A XTS 10.00; Provider B XTS 7.00");
    const page = screen.getByRole("heading", { name: "Revenue per month", level: 1 }).closest(".container") as HTMLElement;
    expect(within(page).getByRole("link", { name: "Exchange rates" })).toHaveAttribute("href", "/finance/rates");
  });

  it("keeps the Client column fixed and opaque over the scrolled months, so nothing shows through", async () => {
    renderApp("/finance/revenue/by-month", meWith("finance.revenue", "clients.business_metrics", "servers.costs", "finance.view"), serve(WITH_COSTS));
    const table = await screen.findByRole("table", { name: "Revenue per client and month" });
    const fixed = [within(table).getByRole("columnheader", { name: "Client" }), within(table).getByRole("rowheader", { name: /Client A/ })];
    for (const cell of fixed) expect(cell).toHaveClass("sticky", "start-0", "z-10", "bg-surface");
    expect(within(table).getByTitle("Client A")).toHaveClass("truncate"); // a long name is cut, its full text in title
  });

  it("over a long period names some months, each under its own bar, and leaves out an amount too near zero to be read", async () => {
    const months = Array.from({ length: 38 }, (_, index) => `${2023 + Math.floor(index / 12)}-${String((index % 12) + 1).padStart(2, "0")}`);
    const amounts = (index: number) => [{ currency: "XXX", amount_minor: index === 20 ? -20_000 : 1_540_000, exponent: 2 }];
    renderApp("/finance/revenue/by-month", meWith("finance.revenue", "clients.business_metrics", "finance.view"),
      serve({ ...REVENUE_ONLY, months, fleet: { revenue: months.map((month, index) => ({ month, amounts: amounts(index) })) } }));
    const chart = await screen.findByRole("figure", { name: /Revenue per month/ });
    const named = within(chart).getAllByText(/^\d{2}\/\d{2}$/);
    expect(named).toHaveLength(10);
    expect(named[0]!.parentElement!.parentElement!.children).toHaveLength(38); // one place per month, as the bars have
    expect(named.filter((name) => !name.classList.contains("hidden"))).toHaveLength(4); // on a narrow chart
    expect(within(chart).queryByText("-200")).toBeNull();
    expect(within(chart).getByText("0")).toBeInTheDocument();
  });

  it("reads in Arabic, with a month below zero drawn and said", async () => {
    renderApp("/finance/revenue/by-month", { ...meWith("finance.revenue", "clients.business_metrics", "servers.costs", "finance.view"), language: "ar" }, serve({ ...WITH_COSTS, fleet: { ...WITH_COSTS.fleet, revenue: REVENUE_ONLY.fleet.revenue } }));
    const table = within(await screen.findByRole("table", { name: "الإيرادات لكل عميل كل شهر" }));
    expect(table.getAllByRole("columnheader").slice(-2).map((cell) => cell.textContent)).toEqual(["إجمالي الإيرادات", "إجمالي التكلفة"]);
    expect(table.getByRole("row", { name: /سيرفرات من غير عميل/ })).toHaveTextContent("الهامش");
    expect(screen.getByRole("figure", { name: /الإيرادات.*XXX/ })).toHaveTextContent(/-25\.00/);
    expect(screen.getByRole("heading", { name: "الإيرادات كل شهر", level: 1 })).toBeVisible();
  });

  it("says so when there is nothing yet", async () => {
    renderApp("/finance/revenue/by-month", meWith("finance.revenue", "clients.business_metrics"), serve({ ...REVENUE_ONLY, clients: [], fleet: { revenue: [] } }));
    expect(await screen.findByText("No revenue yet")).toBeVisible();
  });

  it("offers no export, copy or print, and turns no amount into a float", () => {
    const files = readSources([".tsx"]).filter(([file]) => ["src/features/finance/RevenuePage.tsx", "src/features/finance/MoneyChart.tsx"].includes(file));
    expect(files).toHaveLength(2);
    for (const [, text] of files) {
      expect(text).not.toMatch(/download|\.csv|window\.print|clipboard|toFixed|parseFloat/i);
    }
  });

  describe("the period filter", () => {
    const PERIOD_ANSWER: Revenue = {
      ...WITH_COSTS,
      months: ["2026-10", "2026-11", "2026-12"],
      period: { name: "lifetime", from: "2026-10-03", to: "2026-12-24" },
      series_truncated: false,
      clients: [{
        client: { id: "c1", name: "Client A" },
        months: [
          { month: "2026-10", revenue: [xxx(100)], complete: true, cost: [xts(10)], margin: null },
          { month: "2026-11", revenue: [xxx(200)], complete: true, cost: [xts(20)], margin: null },
          { month: "2026-12", revenue: [xxx(300)], complete: false, cost: null, margin: null },
        ],
        revenue_total: [xxx(600)], cost_total: [xts(30)],
      }],
      fleet: {
        revenue: [{ month: "2026-10", amounts: [xxx(100)] }, { month: "2026-11", amounts: [xxx(200)] }, { month: "2026-12", amounts: [xxx(300)] }],
        cost: [{ month: "2026-10", amounts: [xts(10)] }, { month: "2026-11", amounts: [xts(20)] }],
      },
      providers: [{ provider: "Provider A", months: [{ month: "2026-10", amounts: [xts(10)] }, { month: "2026-11", amounts: [xts(20)] }], total: [xts(30)] }],
    };

    it.each([
      ["7 days", "?period=7d"], ["30 days", "?period=30d"], ["This month", "?period=this_month"], ["Last month", "?period=last_month"],
      ["This year", "?period=this_year"], ["Lifetime", "?period=lifetime"],
    ])("choosing %s asks for %s; the default asks for none", async (label, query) => {
      const user = userEvent.setup();
      const { fetch } = renderApp("/finance/revenue/by-month", meWith("finance.revenue", "clients.business_metrics"), serve(REVENUE_ONLY));
      expect(await screen.findByRole("radio", { name: "Last 12 months" })).toBeChecked();
      await user.click(screen.getByRole("radio", { name: label }));
      await screen.findByRole("table", { name: "Revenue per client and month" });
      expect(requestsOf(fetch).filter((line) => line.includes("/api/finance/"))).toEqual(["GET /api/finance/revenue/", `GET /api/finance/revenue/${query}`]);
    });

    it("keeps the period in the URL: a reload with it asks for it, choosing writes it, an invalid one is ignored", async () => {
      const user = userEvent.setup();
      const loaded = renderApp("/finance/revenue?x=1&period=last_month", meWith("finance.revenue", "clients.business_metrics"), serve(REVENUE_ONLY));
      expect(await screen.findByRole("radio", { name: "Last month" })).toBeChecked();
      await screen.findByRole("table", { name: "Revenue per client and month" });
      expect(requestsOf(loaded.fetch).filter((line) => line.includes("/api/finance/"))).toEqual(["GET /api/finance/revenue/?period=last_month"]);
      await user.click(await screen.findByRole("radio", { name: "Lifetime" }));
      expect(loaded.router.state.location.search).toBe("?x=1&period=lifetime");
    });

    it("ignores an invalid period in the URL", async () => {
      const { fetch } = renderApp("/finance/revenue?period=custom&from=2026-03-01", meWith("finance.revenue", "clients.business_metrics"), serve(REVENUE_ONLY));
      expect(await screen.findByRole("radio", { name: "Last 12 months" })).toBeChecked();
      await screen.findByRole("table", { name: "Revenue per client and month" });
      expect(requestsOf(fetch).filter((line) => line.includes("/api/finance/"))).toEqual(["GET /api/finance/revenue/"]);
    });

    it("a custom range asks only once both days are chosen", async () => {
      const user = userEvent.setup();
      const { fetch } = renderApp("/finance/revenue/by-month", meWith("finance.revenue", "clients.business_metrics"), serve(REVENUE_ONLY));
      await user.click(await screen.findByRole("radio", { name: "Custom" }));
      await user.click(screen.getByRole("button", { name: "From" }));
      await chooseDay(user, "2026-03-01");
      expect(requestsOf(fetch).filter((line) => line.includes("/api/finance/"))).toEqual(["GET /api/finance/revenue/"]);
      await user.click(screen.getByRole("button", { name: "To" }));
      await chooseDay(user, "2026-03-31");
      await user.click(screen.getByRole("button", { name: "Show this period" }));
      await screen.findByRole("table", { name: "Revenue per client and month" });
      expect(requestsOf(fetch).filter((line) => line.includes("/api/finance/"))).toEqual([
        "GET /api/finance/revenue/", "GET /api/finance/revenue/?period=custom&from=2026-03-01&to=2026-03-31",
      ]);
    });

    it("lifetime shows the period, the complete months' cost and an open month's revenue alone", async () => {
      const user = userEvent.setup();
      renderApp("/finance/revenue/by-month", meWith("finance.revenue", "clients.business_metrics", "servers.costs", "finance.view"),
        (_request, url) => (url.pathname === "/api/finance/revenue/" ? Response.json(url.search ? PERIOD_ANSWER : WITH_COSTS) : undefined));
      await user.click(await screen.findByRole("radio", { name: "Lifetime" }));
      const table = await screen.findByRole("table", { name: "Revenue per client and month" });
      expect(within(table).getAllByRole("columnheader").map((cell) => cell.textContent)).toEqual(
        ["Client", "Oct 2026", "Nov 2026", "Dec 2026", "Total revenue", "Total cost"],
      );
      expect(within(table).getByRole("row", { name: /Client A/ })).toHaveTextContent("XXX 6.00");
      expect(screen.getByText(/Cost and margin only for complete months\./)).toBeVisible();
      expect(screen.getByText("3 Oct to 24 Dec 2026")).toBeVisible();
      expect(screen.getByRole("group", { name: "Server cost, selected period (XTS): XTS 0.30" })).toBeVisible();
      // the provider table keeps its columns under the same months
      const providers = screen.getByRole("table", { name: "Server cost per provider" });
      expect(within(providers).getByRole("row", { name: /Provider A/ })).toHaveTextContent("Provider AXTS 0.10XTS 0.20—XTS 0.30");
    });
  });
});
