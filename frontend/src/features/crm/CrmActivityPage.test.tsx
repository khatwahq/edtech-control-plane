import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { apiError, chooseOption, meWith, requestsOf } from "@/test/api";
import { FEED, READER, SALES, SUMMARY, crmServer } from "@/test/crm";
import { renderApp } from "@/test/renderApp";

type Answer = Parameters<typeof crmServer>[0];
const open = (path = "/crm/activity", me = READER, answer?: Answer) => renderApp(path, me, crmServer(answer));
const feedsOf = (fetch: Parameters<typeof requestsOf>[0]) => requestsOf(fetch).filter((line) => line.startsWith("GET /api/crm/activity/?"));
const table = async () => { await screen.findAllByRole("link", { name: "Sample Prospect 1" }); return within(await screen.findByRole("table", { name: "Activity" })); };

describe("CRM activity", () => {
  it("without a CRM permission: no access and no data", async () => {
    const { fetch } = open("/crm/activity", meWith("clients.view"));
    expect(await screen.findByText("You don't have access to this page")).toBeVisible();
    expect(requestsOf(fetch).filter((line) => line.includes("/api/crm"))).toEqual([]);
  });

  it("is one of the leads' three pages, and keeps Leads marked in the sidebar", async () => {
    open();
    const tabs = within(await screen.findByRole("navigation", { name: "Leads pages" }));
    expect(tabs.getByRole("link", { name: "Activity" })).toHaveAttribute("aria-current", "page");
    expect(tabs.getByRole("link", { name: "All leads" })).toHaveAttribute("href", "/crm/leads");
    expect(within(screen.getByRole("region", { name: "Workspace" })).getByRole("link", { name: /^Leads/ })).toHaveAttribute("aria-current", "page");
  });

  it("shows the server's figures for everyone and for each salesperson", async () => {
    open();
    expect(await screen.findByText("9 answered")).toBeVisible();
    expect(screen.getByText("3 still overdue")).toHaveClass("text-danger");
    const sellers = within(screen.getByRole("table", { name: "Salespeople" }));
    expect(sellers.getAllByRole("row").slice(1).map((row) => within(row).getAllByRole("cell").slice(1).map((cell) => cell.textContent))).toEqual([
      ["8", "31", "11", "Done9·Overdue1"], ["0", "2", "2", "Done0·Overdue0"],
    ]);
  });

  it("lists the actions of 7 days by day, each day with the server's own count", async () => {
    const { fetch } = open();
    const rows = (await table()).getAllByRole("row");
    expect(rows.map((row) => row.textContent)).toEqual([
      "WhenWhoLeadKindResultWhat was saidStage change",
      expect.stringMatching(/8 Dec 20267$/), "1:10 PMOp EratorSample Prospect 1Sample BrandCallInterestedWants a demo.NewContacted",
      "11:00 AMSample SellerSample Prospect 1Sample BrandNoteNotePrefers evenings.—",
      expect.stringMatching(/7 Dec 20261$/), "11:00 AMOp EratorSample Prospect 1Sample BrandWhatsAppSent——",
    ]);
    expect(within(rows[2]!).getByRole("link", { name: "Sample Prospect 1" })).toHaveAttribute("href", "/crm/leads/p1");
    expect(feedsOf(fetch)).toEqual(["GET /api/crm/activity/?period=7d"]);
    expect(screen.getByText("Every action on every lead, newest first")).toBeVisible();
  });

  it("asks for one day as a range, and keeps the word in the address", async () => {
    const user = userEvent.setup();
    const { fetch, router } = open();
    await table();
    await user.click(screen.getByRole("radio", { name: "Today" }));
    await waitFor(() => expect(feedsOf(fetch).at(-1)).toMatch(/\?period=custom&from=(\d{4}-\d\d-\d\d)&to=\1$/));
    expect(router.state.location.search).toBe("?period=today");
  });

  it("filters by person, kind and result; another kind drops a result it does not have", async () => {
    const user = userEvent.setup();
    const { fetch } = open("/crm/activity?page=2");
    await table();
    await chooseOption(user, screen.getByRole("combobox", { name: "Salesperson" }), "Sample Seller");
    await chooseOption(user, screen.getByRole("combobox", { name: "Kind" }), "Call");
    await chooseOption(user, screen.getByRole("combobox", { name: "Result" }), "Busy");
    await waitFor(() => expect(feedsOf(fetch).at(-1)).toBe("GET /api/crm/activity/?period=7d&seller=u2&kind=call&outcome=busy"));
    await chooseOption(user, screen.getByRole("combobox", { name: "Kind" }), "Note");
    await waitFor(() => expect(feedsOf(fetch).at(-1)).toBe("GET /api/crm/activity/?period=7d&seller=u2&kind=note"));
    expect(screen.getByRole("combobox", { name: "Result" })).toBeDisabled();
  });

  it("a salesperson who sees only their own leads is offered only themselves, and the staff list is not asked for", async () => {
    const user = userEvent.setup();
    const { fetch } = open("/crm/activity", SALES);
    await table();
    expect(screen.getByText("Every action on your leads, newest first")).toBeVisible();
    await user.click(screen.getByRole("combobox", { name: "Salesperson" }));
    expect((await screen.findAllByRole("option")).map((option) => option.textContent)).toEqual(["Salesperson: all", "Me"]);
    expect(requestsOf(fetch)).not.toContain("GET /api/crm/assignees/");
  });

  it("turns the pages", async () => {
    const user = userEvent.setup();
    const { fetch } = open("/crm/activity", READER, (_request, url) => {
      if (url.pathname !== "/api/crm/activity/") return undefined;
      const second = url.searchParams.get("page") === "2";
      return Response.json({ ...FEED, count: 53, next: second ? null : "http://testserver/?page=2", previous: second ? "http://testserver/" : null });
    });
    await user.click(await screen.findByRole("button", { name: "Next" }));
    expect(await screen.findByText("51 to 53 of 53")).toBeVisible();
    expect(feedsOf(fetch).at(-1)).toBe("GET /api/crm/activity/?period=7d&page=2");
  });

  it("an empty period says so, and the filters can be cleared", async () => {
    const user = userEvent.setup();
    const { router } = open("/crm/activity?period=30d&kind=demo", READER, (_request, url) => (url.pathname === "/api/crm/activity/" ? Response.json({ ...FEED, count: 0, results: [], days: [] }) : undefined));
    expect(await screen.findByText("Nothing was done in this period")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Clear all" }));
    await waitFor(() => expect(router.state.location.search).toBe("?period=30d"));
  });

  it("figures that fail do not hide the list, and the other way round", async () => {
    const user = userEvent.setup();
    let broken = "/api/crm/activity/summary/";
    open("/crm/activity", READER, (_request, url) => (url.pathname === broken ? apiError(500, "server_error") : undefined));
    expect(await screen.findByText("We could not load the figures")).toBeVisible();
    await table();
    broken = "/api/crm/activity/";
    await user.click(screen.getByRole("button", { name: /try again/i }));
    expect(await screen.findByText("9 answered")).toBeVisible();
    await user.click(screen.getByRole("radio", { name: "30 days" }));
    expect(await screen.findByText("We could not load the activity")).toBeVisible();
  });

  it("nobody did anything this week: the figures are zeros and there is no empty table of salespeople", async () => {
    open("/crm/activity", READER, (_request, url) => (url.pathname === "/api/crm/activity/summary/" ? Response.json({ ...SUMMARY, totals: { ...SUMMARY.totals, followups_overdue: 0 }, sellers: [] }) : undefined));
    expect(await screen.findByText("None overdue")).toBeVisible();
    expect(screen.queryByRole("table", { name: "Salespeople" })).toBeNull();
  });
});
