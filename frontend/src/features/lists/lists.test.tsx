import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { matchRoutes } from "react-router";

import { listReaders } from "@/components/layout/navigation";
import { BOARD_AR } from "@/i18n/designBoards";
import { meWith, requestsOf } from "@/test/api";
import { renderApp } from "@/test/renderApp";

import { SETTINGS_LISTS } from "./lists";

const entry = (id: string, name: string, extra = {}) => ({ id, name, order: 1, is_active: true, is_default: false, version: 1, servers: 0, ...extra });
const KEPT = { providers: [entry("p1", "Provider A", { is_default: true })], plans: [], regions: [], os_images: [entry("o1", "Ubuntu 24.04 LTS")], currencies: [entry("c1", "EGP", { is_default: true })] };
const OLD = { providers: KEPT.providers, plans: [], regions: [] };
const catalogs = (data: object = KEPT) => (_request: Request, url: URL) => {
  if (url.pathname === "/api/catalogs/") return Response.json(data);
  if (url.pathname === "/api/catalogs/currencies/") return Response.json({ results: KEPT.currencies });
  return undefined;
};
const EVERY = [...listReaders];

/** Each group shown, with the lists under it. */
async function shown() {
  await screen.findByRole("heading", { name: "Lists", level: 1 });
  return screen.queryAllByRole("region").filter((region) => region.getAttribute("aria-labelledby")?.startsWith("lists-"))
    .map((region) => [within(region).getByRole("heading").textContent, within(region).getAllByRole("link").map((link) => link.getAttribute("href"))]);
}
const SERVERS = ["/catalogs?list=providers", "/catalogs?list=plans", "/catalogs?list=regions", "/catalogs?list=os_images"];
const SALES = ["/pipeline", "/pipeline?tab=lost-reasons", "/pipeline?tab=sources"];

describe("Settings, Lists", () => {
  it("groups every list by where it is used, for someone who may open them all", async () => {
    renderApp("/lists", meWith(...EVERY), catalogs());
    await screen.findByRole("link", { name: /Currencies/ });
    expect(await shown()).toEqual([
      ["Servers", SERVERS],
      ["Finance", ["/catalogs?list=currencies", "/finance/expense-categories", "/finance/vendors"]],
      ["Sales", ["/packages", ...SALES]],
    ]);
    expect(within(screen.getByRole("navigation", { name: "Settings" })).getByRole("link", { name: "Lists" })).toHaveAttribute("aria-current", "page");
  });

  it.each([
    ["finance.expenses.view", [["Finance", ["/finance/expense-categories", "/finance/vendors"]]]],
    ["features.manage", [["Sales", ["/packages"]]]],
    ["crm.view", [["Sales", SALES]]],
  ])("%s sees only its own lists, and no empty group", async (key, groups) => {
    const { fetch } = renderApp("/lists", meWith(key), catalogs());
    expect(await shown()).toEqual(groups);
    expect(requestsOf(fetch).filter((line) => line.includes("/api/catalogs"))).toEqual([]);
  });

  it("leaves out the lists an older server does not keep", async () => {
    const { fetch } = renderApp("/lists", meWith("servers.manage"), catalogs(OLD));
    await waitFor(() => expect(requestsOf(fetch)).toContain("GET /api/catalogs/"));
    expect(await shown()).toEqual([["Servers", SERVERS.slice(0, 3)]]);
  });

  it("is not for someone who may open none of them", async () => {
    renderApp("/lists", meWith("audit.view"), catalogs());
    expect(await screen.findByText("You don't have access to this page")).toBeVisible();
  });

  it("each list leads to a page that exists, open to the same people", async () => {
    const { router } = renderApp("/account", meWith());
    for (const list of SETTINGS_LISTS) {
      const found = matchRoutes(router.routes, list.to)!;
      expect(found.at(-1)!.route.path, list.id).not.toBe("*");
      const asks = (found.at(-1)!.route as { element?: { props: { anyOf?: string[] } } }).element!.props.anyOf;
      expect([...asks!].sort(), list.id).toEqual([...list.readers].sort());
    }
  });

  it("the page of a list shows its group beside it and the way back to all of them", async () => {
    renderApp("/catalogs?list=currencies", meWith(...EVERY), catalogs());
    expect(await screen.findByRole("heading", { name: "Currencies", level: 1 })).toBeVisible();
    const nav = within(screen.getAllByRole("navigation", { name: "Lists" })[0]!);
    await waitFor(() => expect(nav.getAllByRole("link").map((link) => link.textContent)).toEqual(["All lists", "Currencies", "Expense categories", "Vendors"]));
    expect(nav.getByRole("link", { name: "Currencies" })).toHaveAttribute("aria-current", "page");
    expect(nav.getByRole("link", { name: "All lists" })).toHaveAttribute("href", "/lists");
  });

  it.each([["/catalogs", "Server plans"], ["/catalogs?list=regions", "Regions"], ["/packages", "Packages"]])("an old link still lands: %s", async (path, title) => {
    renderApp(path, meWith(...EVERY), catalogs());
    expect(await screen.findByRole("heading", { name: title, level: 1 })).toBeVisible();
  });

  it("speaks Arabic", async () => {
    for (const { label, used } of SETTINGS_LISTS) expect([BOARD_AR[label], BOARD_AR[used]], label).toEqual([expect.any(String), expect.any(String)]);
    renderApp("/lists", { ...meWith(...EVERY), language: "ar" }, catalogs());
    expect(await screen.findByRole("heading", { name: "القوايم", level: 1 })).toBeVisible();
    expect(screen.getAllByRole("heading", { level: 2 }).map((heading) => heading.textContent)).toEqual(expect.arrayContaining(["السيرفرات", "المالية", "المبيعات"]));
  });
});

describe("Manage this list, beside a select", () => {
  const category = (id: string, name: string) => ({ id, name, name_ar: name, slug: id, active: true, version: 1 });
  const none = { amount_minor: 0, currency: "EGP", exponent: 2, rows_without_rate: 0 };
  const REPORT = {
    period: { name: "this_month", from: "2026-12-01", to: "2026-12-24" }, totals: [], converted: { ...none, rows_converted: 0, totals_without_rate: [] }, recurring: none,
    by_category_converted: [], by_vendor_converted: [], by_month: [], by_category: [], by_vendor: [], by_client: [], by_service: [],
  };
  function expenses(categories: () => object[]) {
    return (request: Request, url: URL) => {
      if (url.pathname === "/api/finance/expense-categories/") return Response.json({ results: categories() });
      if (url.pathname === "/api/finance/expense-report/") return Response.json(REPORT);
      if (request.method === "GET" && url.pathname.startsWith("/api/finance/")) return Response.json({ results: [], count: 0, next: null, previous: null });
      return catalogs()(request, url);
    };
  }
  const openForm = async (keys: string[], categories = () => [category("a", "Hosting")]) => {
    const user = userEvent.setup();
    const view = renderApp("/finance/expenses", meWith("finance.expenses.manage", ...keys), expenses(categories));
    await user.click((await screen.findAllByRole("button", { name: /Add expense/ }))[0]!);
    return { ...view, user, form: within(await screen.findByRole("dialog", { name: "Add expense" })) };
  };

  it("opens each list in a new tab, for someone who may open it", async () => {
    const { form } = await openForm(["servers.manage"]);
    for (const [name, to] of [["Vendors", "/finance/vendors"], ["Expense categories", "/finance/expense-categories"], ["Currencies", "/catalogs?list=currencies"]] as const) {
      const link = await form.findByRole("link", { name: `Manage this list: ${name}` });
      expect(link).toHaveAttribute("href", to);
      expect(link).toHaveAttribute("target", "_blank");
    }
  });

  it("is not offered for a list this person may not open", async () => {
    const { form } = await openForm([]);
    expect(await form.findByRole("link", { name: "Manage this list: Expense categories" })).toBeVisible();
    expect(form.queryByRole("link", { name: "Manage this list: Currencies" })).toBeNull();
  });

  it("keeps what was typed, and offers what was added meanwhile", async () => {
    const rows = [category("a", "Hosting")];
    const { form, user } = await openForm([], () => rows);
    await user.type(form.getByLabelText(/^Amount/), "125");
    const link = await form.findByRole("link", { name: "Manage this list: Expense categories" });
    link.addEventListener("click", (event) => event.preventDefault()); // jsdom opens no tab
    fireEvent.click(link);
    rows.push(category("b", "Just added"));
    fireEvent.focus(window);
    await user.click(form.getByRole("combobox", { name: "Category" }));
    expect(await screen.findByRole("option", { name: "Just added" })).toBeVisible();
    expect(screen.getByLabelText(/^Amount/)).toHaveValue("125");
  });
});
