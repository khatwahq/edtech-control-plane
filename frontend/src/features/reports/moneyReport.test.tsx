import { cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { apiError, meWith, requestsOf } from "@/test/api";
import { renderApp } from "@/test/renderApp";
import { MONEY_REPORT } from "@/test/reports";

import { unbroken } from "./kit/unbroken";
import type { MoneyReport } from "./reportsApi";

const MAY = ["finance.revenue", "clients.business_metrics", "finance.expenses.view"];

function open(body: MoneyReport | (() => Response) = MONEY_REPORT, path = "/reports/money", permissions = MAY) {
  return renderApp(path, meWith(...permissions), (_request, url) => {
    if (url.pathname === "/api/reports/money/") return typeof body === "function" ? body() : Response.json(body);
    return Response.json({ results: [], count: 0, next: null, previous: null });
  });
}
const card = async (name: string) => within(await screen.findByRole("region", { name }));
const kpi = async (name: string) => await screen.findByRole("group", { name });
const row = (region: ReturnType<typeof within>, name: string) => [...region.getByRole("rowheader", { name }).closest("[role=row]")!.children].map((cell) => cell.textContent);

describe("Reports, Money", () => {
  it("opens from /reports, asks once for this month and says the days and what they are compared with", async () => {
    const { fetch } = open();
    expect(await screen.findByText("1 to 27 Dec 2026, compared with the same days of November.")).toBeVisible();
    expect(requestsOf(fetch).filter((line) => line.includes("/api/reports/") && !line.includes("/library/"))).toEqual([expect.stringContaining("/api/reports/money/?period=this_month")]);
    expect(await kpi("Collected")).toHaveTextContent(/EGP 38,500.*24%vs November/);
    expect(await kpi("Not collected yet")).toHaveTextContent("EGP 1,850 of it is late");
    expect(await kpi("Collected per student")).toHaveTextContent("EGP 4.85EGP 38,500 from 9 clients ÷ 7,940 students");
  });

  it("shows a chart and the same numbers as a table", async () => {
    open();
    const billed = await card("Invoiced against collected");
    expect(billed.getByRole("img", { name: "Dec: Invoiced 42,650 · Collected 38,500" })).toBeInTheDocument();
    await userEvent.click(billed.getByRole("radio", { name: "Table" }));
    expect(row(billed, "Sep")).toEqual(["Sep", "EGP11,300", "EGP9,500"]);
  });

  it.each([
    ["en", "Money per client and month", "Client", "Paid in all"],
    ["ar", "الإيراد لكل عميل وشهر · قيمة العميل على طول", "العميل", "إجمالي ما دفع"],
  ] as const)("on a phone a wide table is a card for each row, every value under its column's name (%s)", async (language, title, client, paid) => {
    renderApp("/reports/money", { ...meWith(...MAY), language }, (_request, url) => Response.json(url.pathname === "/api/reports/money/" ? MONEY_REPORT : { results: [], count: 0, next: null, previous: null }));
    const wide = await card(title);
    const table = wide.getByRole("table");
    expect(table).toHaveClass("max-[760px]:min-w-0!"); // over its least width: nothing to scroll sideways
    const [heads, ...rows] = wide.getAllByRole("row");
    expect(heads).toHaveClass("max-[760px]:sr-only");
    const names = [...heads!.children].map((head) => head.textContent);
    expect(names).toEqual(expect.arrayContaining([client, paid]));
    for (const one of rows) {
      expect(one).toHaveClass("max-[760px]:grid-cols-2!");
      expect([...one.children].map((cell) => cell.getAttribute("data-label"))).toEqual(names);
      for (const cell of one.children) expect(cell).toHaveClass("text-start", "max-[760px]:data-label:before:content-[attr(data-label)]");
    }
  });

  it("names the month that lost money, and keeps the loss in the table", async () => {
    open();
    const profit = await card("Profit and loss: cash in and out");
    expect(profit.getByText("In pounds. September lost EGP 2,850.")).toBeVisible();
    expect(row(profit, "Profit")).toEqual(["Profit", "7,300", "15,300", "−2,850", "9,784", "17,900", "24,164"]);
  });

  it("says what is not known in words, never as a zero", async () => {
    open({ ...MONEY_REPORT, per_student: { amount_minor: null, students: null, measured: 0, clients: 11 } });
    expect(await kpi("Collected per student")).toHaveTextContent("Not measuredNo client sent its student numbers");
    const clients = await card("Money per client and month");
    expect(row(clients, "Sample Client 09").at(-1)).toMatch(/^—This client has no students yet, or sent no number of them, or it is not counted/);
    expect((await card("What should come in over the next 3 months?")).getByText(/^Not possible yet/)).toBeVisible();
  });

  it.each([["en", "Collected per student", "No students yet"], ["ar", "الإيراد لكل طالب", "لسه مفيش طلاب"]] as const)("does not say that nobody sent a number when it is zero (%s)", async (language, name, line) => {
    const report = { ...MONEY_REPORT, per_student: { amount_minor: null, collected_minor: 0, students: 0, measured: 1, clients: 1 } };
    if (language === "ar") arabic(report); else open(report);
    expect((await kpi(name)).textContent).toMatch(new RegExp(`${line}$`));
  });

  it("warns about clients under half, and never hides the lowest behind the best", async () => {
    const many = Array.from({ length: 9 }, (_, i) => ({ ...MONEY_REPORT.by_client[0]!, client: { id: `x${i}`, name: `Client ${i}` }, margin_bp: 9000 - i * 1000 }));
    open({ ...MONEY_REPORT, by_client: many });
    const margin = await card("What does each client leave us after its cost?");
    expect(margin.getByText("4 clients leave less than half. The least: Client 8.")).toBeVisible();
    expect(margin.getAllByRole("listitem").map((item) => item.firstChild!.textContent)).toEqual(["Client 0", "Client 1", "Client 2", "Client 6", "Client 7", "Client 8"]);
  });

  it("lists what has no exchange rate, once per currency", async () => {
    const usd = [{ currency: "USD", amount_minor: 4000, exponent: 2 }];
    open({ ...MONEY_REPORT, collected: { ...MONEY_REPORT.collected, without_rate: usd }, owed: { ...MONEY_REPORT.owed, without_rate: usd } });
    expect(await screen.findByText(/^Not counted here, because there is no exchange rate:/)).toHaveTextContent("USD 80");
  });

  it("has no profit for one client, and says why", async () => {
    const { fetch } = open({ ...MONEY_REPORT, client: { id: "c1", name: "Sample Client 01" }, profit: { why: "company_wide", cards: null, by_month: null, expenses_by_category: null } }, "/reports/money?client=c1");
    expect((await card("Profit and loss: cash in and out")).getByText(/^Expenses belong to the whole company/)).toBeVisible();
    expect(screen.getByText("From the panel's own records: Sample Client 01 only.")).toBeVisible();
    expect(requestsOf(fetch).some((line) => line.includes("client=c1"))).toBe(true);
  });

  const arabic = (body: MoneyReport) => renderApp("/reports/money?client=c1", { ...meWith(...MAY), language: "ar" }, (_request, url) =>
    Response.json(url.pathname === "/api/reports/money/" ? body : { results: [], count: 0, next: null, previous: null }));
  const plain = () => document.body.textContent!.replace(/[\u2066-\u2069]/g, "");
  const ONE = { id: "c1", name: "Sample Client 01" };

  it("says that the client is not counted, and that its money is", async () => {
    open({ ...MONEY_REPORT, client: { ...ONE, counted: false, counted_from: null } }, "/reports/money?client=c1");
    expect(await screen.findByRole("note")).toHaveTextContent("This client is not counted in the company's numbers: it is still a trial, it is our own, or it is archived. Only its money is counted.");
    cleanup();
    arabic({ ...MONEY_REPORT, client: { ...ONE, counted: false, counted_from: null } });
    expect(await screen.findByRole("note")).toHaveTextContent("العميل ده مش محسوب في أرقام الشركة: لسه في التجربة، أو بتاعنا، أو متأرشف. فلوسه بس هي المحسوبة.");
  });

  it("puts no go-live day beside the money: what was paid before it is in these numbers", async () => {
    const live = { ...MONEY_REPORT, client: { ...ONE, counted: true, counted_from: "2026-10-05" } };
    open(live, "/reports/money?client=c1");
    expect(await screen.findByText("From the panel's own records: Sample Client 01 only.")).toBeVisible();
    expect(await kpi("Collected")).toBeVisible();
    expect(plain()).not.toContain("5 Oct");
    expect(screen.queryByRole("note")).toBeNull();
    cleanup();
    arabic(live);
    expect(await kpi("اتحصّل")).toBeVisible();
    expect(plain()).not.toContain("5 أكتوبر");
    cleanup();
    open({ ...MONEY_REPORT, client: ONE }, "/reports/money?client=c1");
    expect(await screen.findByText("From the panel's own records: Sample Client 01 only.")).toBeVisible();
    expect(screen.queryByRole("note")).toBeNull();
  });

  it("names the money that the students' figure is made of, not all that was collected", async () => {
    const report = { ...MONEY_REPORT, per_student: { amount_minor: 440, collected_minor: 3_493_600, students: 7940, measured: 9, clients: 11 } };
    open(report);
    expect(await kpi("Collected per student")).toHaveTextContent("EGP 34,936 from 9 clients ÷ 7,940 students");
    expect(screen.getByText("From the panel's own records: the money of every client.")).toBeVisible();
    cleanup();
    open({ ...report, per_student: { ...report.per_student, collected_minor: undefined } });
    expect(await kpi("Collected per student")).toHaveTextContent("Collected ÷ 7,940 students (9 clients)");
    cleanup();
    arabic(report);
    await waitFor(() => expect(plain()).toContain("34,936 ج.م من 9 عملاء ÷ 7,940 طالب"));
  });

  it.each([
    ["en", 1, 1, "EGP 50 from 1 client ÷ 1 student"], ["en", 2, 2, "EGP 50 from 2 clients ÷ 2 students"], ["en", 11, 11, "EGP 50 from 11 clients ÷ 11 students"],
    ["ar", 1, 1, "50 ج.م من عميل واحد ÷ طالب واحد"], ["ar", 2, 2, "50 ج.م من عميلين ÷ طالبين"], ["ar", 3, 3, "50 ج.م من 3 عملاء ÷ 3 طلاب"], ["ar", 11, 11, "50 ج.م من 11 عميل ÷ 11 طالب"],
  ] as const)("counts the clients and the students of that figure (%s, %i)", async (language, measured, students, line) => {
    const report = { ...MONEY_REPORT, per_student: { amount_minor: Math.round(5000 / students), collected_minor: 5000, students, measured, clients: measured } };
    if (language === "ar") arabic(report); else open(report);
    const label = language === "ar" ? "الإيراد لكل طالب" : "Collected per student";
    const text = (await kpi(label)).textContent!.replace(/[\u2066-\u2069]/g, "");
    expect(text.endsWith(line)).toBe(true);
  });

  it("asks for one day for Today, and hides the changes when the comparison is off", async () => {
    const { fetch } = open(MONEY_REPORT, "/reports/money?period=today");
    await screen.findByText(/^1 to 27 Dec/);
    expect(requestsOf(fetch).some((line) => /period=custom&from=(\S{10})&to=\1/.test(line))).toBe(true);
    await userEvent.click(screen.getByRole("switch", { name: "Compare with the period before" }));
    expect(await screen.findByText("1 to 27 Dec 2026.")).toBeVisible();
    expect(await kpi("Collected")).not.toHaveTextContent("vs");
  });

  const inArabic = (body: MoneyReport, path = "/reports/money", clients: { id: string; name: string }[] = []) => renderApp(path, { ...meWith(...MAY, "clients.view"), language: "ar" }, (_request, url) =>
    Response.json(url.pathname === "/api/reports/money/" ? body : { results: url.pathname === "/api/clients/" ? clients : [], count: 0, next: null, previous: null }));

  it.each([
    [0, null, null], [1, "فاتورة واحدة لسه ما اتدفعتش كلها، فمش محسوبة هنا.", "واحد من 12 مالوش تكلفة متسجلة أو ما دفعش، فمش متقاس."],
    [2, "فاتورتين لسه ما اتدفعوش كلهم، فمش محسوبين هنا.", "اتنين من 13 مالهمش تكلفة متسجلة أو ما دفعوش، فمش متقاسين."],
    [3, "3 فواتير لسه ما اتدفعتش كلها، فمش محسوبة هنا.", "3 من 14 مالهمش تكلفة متسجلة أو ما دفعوش، فمش متقاسين."],
    [11, "11 فاتورة لسه ما اتدفعتش كلها، فمش محسوبة هنا.", "11 من 22 مالهمش تكلفة متسجلة أو ما دفعوش، فمش متقاسين."],
  ])("counts unpaid invoices and clients without a margin in Arabic: %i", async (n, invoices, clients) => {
    const known = Array.from({ length: 11 }, (_, index) => ({ ...MONEY_REPORT.by_client[0]!, client: { id: `k${index}`, name: `Known ${index}` }, margin_bp: 5000 + index }));
    const unknown = Array.from({ length: n }, (_, index) => ({ ...MONEY_REPORT.by_client[0]!, client: { id: `u${index}`, name: `Unknown ${index}` }, margin_bp: null }));
    inArabic({ ...MONEY_REPORT, by_client: [...known, ...unknown], days_to_pay: { ...MONEY_REPORT.days_to_pay, unpaid: n } });
    await screen.findByRole("group", { name: "اتحصّل" });
    if (invoices && clients) for (const text of [invoices, clients]) expect(plain()).toContain(text);
    else expect(plain()).not.toMatch(/لسه ما اتدفع|فمش متقاس/);
  });

  it("keeps the start of a long English client name in the Arabic filter, with the whole name on hover", async () => {
    const name = "Sample Long Client Name 04";
    inArabic(MONEY_REPORT, "/reports/money?client=c4", [{ id: "c4", name }]);
    const filter = await screen.findByRole("combobox", { name: "العميل" });
    await waitFor(() => expect(filter).toHaveAttribute("title", name));
    expect(within(filter).getByText(name)).toHaveAttribute("dir", "auto");
    expect(within(filter).getByText(name)).toHaveClass("truncate", "max-w-full");
    await userEvent.click(filter);
    await userEvent.click(await screen.findByRole("option", { name: "العميل: الكل" }));
    expect(filter).toHaveTextContent("العميل: الكل");
    expect(filter).not.toHaveAttribute("title");
  });

  it("keeps a code of a sentence on one line", () => {
    const { container } = render(<p>{unbroken("Sample Client 01 · DEMO-SEED-H01-12 · EGP 4,500 top-up, and demo-staging-1 or demo-staging")}</p>);
    expect([...container.querySelectorAll(".whitespace-nowrap")].map((one) => one.textContent)).toEqual(["DEMO-SEED-H01-12", "top-up", "demo-staging-1", "demo-staging"]);
    expect(container).toHaveTextContent("Sample Client 01 · DEMO-SEED-H01-12 · EGP 4,500 top-up, and demo-staging-1 or demo-staging");
  });

  it("offers this year when the period has nothing", async () => {
    const none = { amount_minor: 0, without_rate: [] };
    open({ ...MONEY_REPORT, by_client: [], owed: { ...MONEY_REPORT.owed, ...none }, collected: { ...none, previous_minor: 0, change_bp: null }, invoiced: { ...none, previous_minor: 0, change_bp: null },
      by_month: MONEY_REPORT.by_month.map((one) => ({ ...one, invoiced: none, collected: none })), profit: { why: "company_wide", cards: null, by_month: null, expenses_by_category: null } });
    await userEvent.click(await screen.findByRole("button", { name: "Show this year" }));
    await waitFor(() => expect(screen.getByRole("radio", { name: "Year" })).toBeChecked());
  });

  it("says that the client of an old link is not there, and goes back to all of them", async () => {
    const { fetch } = renderApp("/reports/money?client=gone", meWith(...MAY), (_request, url) => {
      if (url.pathname !== "/api/reports/money/") return Response.json({ results: [], count: 0, next: null, previous: null });
      return url.searchParams.get("client") ? apiError(400, "invalid", { fields: { client: ["No such client."] } }) : Response.json(MONEY_REPORT);
    });
    expect(await screen.findByText("This client was not found")).toBeVisible();
    expect(screen.queryByText(/Trying again/)).toBeNull();
    await userEvent.click(screen.getByRole("button", { name: "All clients" }));
    expect(await kpi("Collected")).toHaveTextContent("EGP 38,500");
    expect(requestsOf(fetch).filter((line) => line.includes("client=gone"))).toHaveLength(1);
  });

  it("does not try again by itself after a refusal, only after a failure that can pass", async () => {
    open(() => apiError(403, "permission_denied"));
    expect(await screen.findByText("We could not load this report")).toBeVisible();
    expect(screen.queryByText(/Trying again/)).toBeNull();
  });

  it("says that it could not load, with a way to try again", async () => {
    open(() => apiError(500, "server_error"));
    expect(await screen.findByText("We could not load this report")).toBeVisible();
    expect(screen.getByRole("button", { name: "Try again" })).toBeVisible();
  });

  it.each([[["finance.expenses.view"]], [["finance.revenue", "clients.business_metrics"]]])("is refused without all it needs: %j", async (permissions) => {
    const { fetch } = open(MONEY_REPORT, "/reports/money", permissions);
    expect(await screen.findByText("You don't have access to this page")).toBeVisible();
    expect(requestsOf(fetch).some((line) => line.includes("/api/reports/"))).toBe(false);
  });
});
