import { cleanup, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { meWith, requestsOf } from "@/test/api";
import { renderApp } from "@/test/renderApp";
import { OVERVIEW_MONEY, OVERVIEW_REPORT } from "@/test/reports";

import type { AttentionItem, OverviewReport } from "./reportsApi";

const ALL = ["clients.business_metrics", "finance.revenue", "finance.view", "finance.expenses.view", "aireviewer.view", "aireviewer.costs"];
const open = (changes: Partial<OverviewReport> = {}, permissions = ALL, path = "/reports/overview") => renderApp(path, meWith(...permissions), (_request, url) =>
  Response.json(url.pathname === "/api/reports/overview/" ? { ...OVERVIEW_REPORT, ...changes } : { results: [], count: 0, next: null, previous: null }));
const card = async (name: string) => within(await screen.findByRole("region", { name }));
const kpi = (name: string) => screen.findByRole("group", { name });
const row = (region: ReturnType<typeof within>, name: string) => [...region.getByRole("rowheader", { name }).closest("[role=row]")!.children].map((cell) => cell.textContent);
const attention = (...items: AttentionItem[]) => ({ attention: { as_of: "2026-12-27", hidden: [], items } });

describe("Reports, Overview", () => {
  it("is where the section opens, with the eight numbers", async () => {
    open({}, ALL, "/reports");
    expect(await kpi("Collected")).toHaveTextContent("EGP 38,500");
    expect(await kpi("Comes back every month")).toHaveTextContent("EGP 6,900Support share, and $950 from Khatwa AI beside it");
    expect(await kpi("Late")).toHaveTextContent("EGP 1,8501 invoice, 13 days late");
    expect(await kpi("Net profit")).toHaveTextContent("EGP 24,164");
    expect(await kpi("Khatwa AI margin")).toHaveTextContent("73%Cost $257 of $950 revenue");
    expect(await kpi("Live clients")).toHaveTextContent("119 clients sent a report today");
    expect(await kpi("Students, active in 30 days")).toHaveTextContent(/4,655.*7%.*vs November.*of 7,940/);
  });

  it.each([
    ["en", "This client is not counted in the company's numbers: it is still a trial, it is our own, or it is archived.", "Only its money is counted.", "Its students and use are counted from", "5 Oct 2026."],
    ["ar", "العميل ده مش محسوب في أرقام الشركة: لسه في التجربة، أو بتاعنا، أو متأرشف.", "فلوسه بس هي المحسوبة.", "طلابه واستخدامه محسوبين من", "5 أكتوبر 2026."],
  ] as const)("says whether the one client is counted, and since when (%s)", async (language, note, money, since, day) => {
    const show = (changes: Partial<OverviewReport>) => renderApp("/reports/overview?client=c1", { ...meWith(...ALL), language }, (_request, url) =>
      Response.json(url.pathname === "/api/reports/overview/" ? { ...OVERVIEW_REPORT, clients: { ...OVERVIEW_REPORT.clients, count: 1 }, ...changes } : { results: [], count: 0, next: null, previous: null }));
    const plain = () => document.body.textContent!.replace(/[\u2066-\u2069]/g, "");
    const one = { id: "c1", name: "Sample Client 01" };
    const trial = { ...one, counted: false, counted_from: null };
    show({ client: trial });
    expect((await screen.findByRole("note")).textContent).toBe(`${note} ${money}`);
    cleanup();
    show({ client: trial, money: { hidden: true }, khatwa_ai: { hidden: true } }); // no money on the page: no word about it
    expect((await screen.findByRole("note")).textContent).toBe(note);
    cleanup();
    show({ client: { ...one, counted: true, counted_from: "2026-10-05" } });
    await waitFor(() => expect(plain()).toContain(`${since} ${day}`));
    expect(screen.queryByRole("note")).toBeNull();
    cleanup();
    show({ client: one });
    await kpi(language === "ar" ? "العميل" : "Client"); // not any region: the toasts' one is there before the numbers are
    expect(plain()).not.toContain(since);
    expect(screen.queryByRole("note")).toBeNull();
    cleanup();
    show({ client: trial, clients: { ...OVERVIEW_REPORT.clients, count: 0 } }); // archived: the page itself says so
    await waitFor(() => expect(plain()).toContain(one.name));
    expect(screen.queryByRole("note")).toBeNull();
  });

  it.each([
    ["en", "Live clients", "Client", "Only the clients that are live today: a trial or an archived one is in no month."],
    ["ar", "عملاء لايف", "العميل", "العملاء اللايف دلوقتي بس: اللي لسه في التجربة أو اتأرشف مش محسوب في أي شهر."],
  ] as const)("says that the count is of the clients that are live, and not of the one asked for alone (%s)", async (language, live, one, foot) => {
    const show = (client: OverviewReport["client"]) => renderApp("/reports/overview", { ...meWith(...ALL), language }, (_request, url) =>
      Response.json(url.pathname === "/api/reports/overview/" ? { ...OVERVIEW_REPORT, client } : { results: [], count: 0, next: null, previous: null }));
    show(null);
    expect(await kpi(live)).toHaveTextContent("11");
    expect(screen.getByText(foot)).toBeInTheDocument();
    cleanup();
    show({ id: "c1", name: "Sample Client 01" });
    expect(await kpi(one)).toBeInTheDocument();
    expect(screen.queryByRole("group", { name: live })).toBeNull();
  });

  it.each(["en", "ar"] as const)("cuts a long name in the ring's list at its own end, and keeps it on the page's side (%s)", async (language) => {
    renderApp("/reports/overview", { ...meWith(...ALL), language }, (_request, url) =>
      Response.json(url.pathname === "/api/reports/overview/" ? OVERVIEW_REPORT : { results: [], count: 0, next: null, previous: null }));
    const name = await screen.findByTitle("Khatwa AI");
    expect(name).toHaveAttribute("dir", "auto");
    expect(name).toHaveClass("min-w-0", "truncate");
    expect(name.parentElement).toHaveClass("flex", "min-w-0");
    expect(name.parentElement).not.toHaveAttribute("dir");
  });

  it("joins names in Arabic with a word after «و»: it never touches a Latin name or a number", async () => {
    const rows = ["A", "B", "C"].map((name) => ({ client: { id: name, name }, growth_bp: -2000 }));
    const { collected } = OVERVIEW_REPORT.week;
    if (collected.hidden) throw new Error("the sample has its money");
    const report = { ...OVERVIEW_REPORT,
      attention: { ...OVERVIEW_REPORT.attention, items: [{ code: "losing_students" as const, count: 7, rows }, ...OVERVIEW_REPORT.attention.items.filter((item) => item.code === "no_report")] },
      week: { ...OVERVIEW_REPORT.week, collected: { ...collected, clients: 2, rows: ["A", "B"].map((name) => ({ ...collected.rows[0]!, client: { id: name, name } })) } },
      students: { ...OVERVIEW_REPORT.students, by_week: OVERVIEW_REPORT.students.by_week.map((week, index) => ({ ...week, measured: index === 0 ? 5 : 9 })) } };
    renderApp("/reports/overview", { ...meWith(...ALL), language: "ar" }, (_request, url) =>
      Response.json(url.pathname === "/api/reports/overview/" ? report : { results: [], count: 0, next: null, previous: null }));
    await kpi("عملاء لايف");
    const page = (document.querySelector("main") ?? document.body).textContent!.replace(/[\u2066-\u2069]/g, "");
    for (const text of ["A نزل 20%، B نزل 20%، وكمان 5 غيرهم", "Sample Client 09 من 9 أيام، وكمان Sample Client 11 من 8 أيام", "أكترهم عند Sample Client 14 وعند Sample Client 03.", "من A ومن B.",
      "اللي بعتوا تقرير كانوا 5 عملاء في أول أسبوع، وبقوا 9 في الأخير"]) expect(page).toContain(text);
    expect(page.match(/(?<![\p{Script=Arabic}\p{M}])و\s*[A-Za-z0-9].{0,20}/gu)).toBeNull();
  });

  it.each([
    ["en", "What changed this week", /Active students rose by 19\.$/, /Active students rose by 85, the most at Sample Client 14 and Sample Client 03\./],
    ["ar", "إيه اللي اتغيّر الأسبوع ده", /الطلاب النشطين زادوا 19\.$/, /الطلاب النشطين زادوا 85، أكترهم عند Sample Client 14 وعند Sample Client 03\./],
  ] as const)("names who moved the students most only among several clients (%s)", async (language, title, alone, together) => {
    const one = { id: "c1", name: "Sample Client 01" };
    const show = (changes: Partial<OverviewReport>) => renderApp("/reports/overview", { ...meWith(...ALL), language }, (_request, url) =>
      Response.json(url.pathname === "/api/reports/overview/" ? { ...OVERVIEW_REPORT, ...changes } : { results: [], count: 0, next: null, previous: null }));
    const text = async () => (await screen.findByRole("region", { name: title })).textContent!.replace(/[\u2066-\u2069]/g, "");
    show({});
    expect(await text()).toMatch(together);
    cleanup();
    show({ client: one, week: { ...OVERVIEW_REPORT.week, students: { change: 19, clients: 1, most: [{ client: one, change: 19 }] }, few_active: [] } });
    expect(await text()).toMatch(alone);
  });

  it.each([
    [0, "محدش بعت تقرير النهارده", null, null, null],
    [1, "عميل واحد بعت تقرير النهارده", null, null, "عميل واحد بس دفع في الشهور دي."],
    [2, "عميلين بعتوا تقرير النهارده", "فاتورتين متأخرين، الأقدم من 13 يوم", null, "عميلين دفعوا في الشهور دي."],
    [3, "3 عملاء بعتوا تقرير النهارده", "3 فواتير متأخرة، الأقدم من 13 يوم", ["، وواحدة كمان", "، وواحد كمان"], "3 عملاء دفعوا في الشهور دي."],
    [4, "4 عملاء بعتوا تقرير النهارده", "4 فواتير متأخرة، الأقدم من 13 يوم", ["، واتنين كمان", "، واتنين كمان"], null],
    [5, "5 عملاء بعتوا تقرير النهارده", "5 فواتير متأخرة، الأقدم من 13 يوم", ["، وكمان 3 غيرهم", "، وكمان 3 غيرهم"], null],
    [11, "11 عميل بعتوا تقرير النهارده", "11 فاتورة متأخرة، الأقدم من 13 يوم", ["، وكمان 9 غيرهم", "، وكمان 9 غيرهم"], null],
    [13, "13 عميل بعتوا تقرير النهارده", "13 فاتورة متأخرة، الأقدم من 13 يوم", ["، وكمان 11 غيرهم", "، وكمان 11 غيرهم"], null],
  ] as const)("counts in Arabic: %i", async (n, sent, late, more, paid) => {
    const who = (index: number) => ({ id: `n${index}`, name: `Client ${index}` });
    const some = Array.from({ length: Math.min(n, 5) }, (_, index) => index);
    const items: AttentionItem[] = n < 2 ? [] : [
      { code: "invoice_late", count: n, rows: some.map((index) => ({ ...OVERVIEW_MONEY.owed.latest[0]!, client: who(index), days: 13, invoice: `INV-000${index}` })) },
      { code: "losing_students", count: n, rows: some.map((index) => ({ client: who(index), growth_bp: -2000 })) }];
    renderApp("/reports/overview", { ...meWith(...ALL), language: "ar" }, (_request, url) => Response.json(url.pathname === "/api/reports/overview/" ? {
      ...OVERVIEW_REPORT, ...attention(...items), clients: { ...OVERVIEW_REPORT.clients, reported_today: n },
      money: { ...OVERVIEW_MONEY, by_client: { rows: some.map((index) => ({ client: who(index), amount_minor: 1000, share_bp: 100 })), others: { clients: 0, amount_minor: 0 }, top_share_bp: null } },
    } : { results: [], count: 0, next: null, previous: null }));
    expect((await kpi("عملاء لايف")).textContent!.replace(/[\u2066-\u2069]/g, "")).toBe(`عملاء لايف11${sent}`);
    const page = document.body.textContent!.replace(/[\u2066-\u2069]/g, "");
    for (const text of [late, ...(more ?? []), paid]) if (text) expect(page).toContain(text);
    if (n >= 2) expect(screen.getAllByText(/^INV-000\d$/).map((one) => one.className)).toEqual(["whitespace-nowrap", "whitespace-nowrap"]);
  });

  it("lists what needs a person, each with the page where it is dealt with", async () => {
    open();
    const needs = await card("Needs you");
    const link = (name: RegExp) => needs.getByRole("link", { name }).getAttribute("href");
    expect(link(/Sample Academy 15 is losing students/)).toBe("/reports/client-health?client=c15");
    expect(link(/Invoice INV-0021 is 13 days late/)).toBe("/finance/invoices?search=INV-0021");
    expect(link(/2 clients sent no report/)).toBe("/reports/client-health");
    expect(link(/The backup of sample-live-03 has a problem/)).toBe("/fleet/servers/s1/status");
    expect(needs.getByText("Sample Client 09 (9 days ago), and Sample Client 11 (8 days ago)")).toBeVisible();
  });

  it("names two of many and counts the rest, from the server's count and not from the names it sent", async () => {
    const rows = ["A", "B", "C"].map((name) => ({ client: { id: name, name }, growth_bp: -2000 }));
    open(attention({ code: "losing_students", count: 7, rows }));
    const needs = await card("Needs you");
    expect(needs.getByText("7 clients are losing students")).toBeVisible();
    expect(needs.getByText("A fell 20%, B fell 20%, and 5 more")).toBeVisible();
  });

  it("does not say that all is well about what this person may not see", async () => {
    open({ money: { hidden: true }, khatwa_ai: { hidden: true }, attention: { as_of: "2026-12-27", hidden: ["money", "client_health"], items: [] }, week: { ...OVERVIEW_REPORT.week, collected: { hidden: true }, sales: { hidden: true } } }, ["clients.business_metrics"]);
    const needs = await card("Needs you");
    expect(needs.getByText("Not looked at, because you have no permission to see it: late invoices, client health.")).toBeVisible();
    expect(screen.queryByRole("group", { name: "Collected" })).toBeNull();
    expect(screen.queryByRole("group", { name: "Khatwa AI margin" })).toBeNull();
    expect(screen.queryByRole("region", { name: "Is the profit growing?" })).toBeNull();
    expect((await card("What changed this week")).queryByText(/collected/)).toBeNull();
  });

  it("writes the week from the facts", async () => {
    open();
    const week = await card("What changed this week");
    expect(week.getAllByRole("listitem").map((item) => item.textContent)).toEqual([
      "We collected EGP 30,000 from Sample Client 14.", "Active students rose by 85, the most at Sample Client 14 and Sample Client 03.",
      "Few students of Sample Client 12 open it: only 14% were active in the week.", "2 demos booked, and we lost no lead.",
    ]);
  });

  it("keeps money without an exchange rate in the sentence and in a line above", async () => {
    const usd = [{ currency: "USD", amount_minor: 4000, exponent: 2 }];
    open({ money: { ...OVERVIEW_MONEY, collected: { ...OVERVIEW_MONEY.collected, without_rate: usd } }, week: { ...OVERVIEW_REPORT.week, collected: { hidden: false, amount_minor: 0, without_rate: usd, clients: 1, rows: [{ client: { id: "a", name: "A" }, amount_minor: 0, without_rate: usd }] } } });
    expect(await screen.findByText("We collected USD 40 from A.")).toBeVisible();
    expect(screen.getByRole("status")).toHaveTextContent("USD 40");
  });

  it("never adds a payment without a rate twice: the support share names its own", async () => {
    const usd = (amount_minor: number) => [{ currency: "USD", amount_minor, exponent: 2 }];
    open({ money: { ...OVERVIEW_MONEY, collected: { ...OVERVIEW_MONEY.collected, without_rate: usd(150000) }, recurring: { ...OVERVIEW_MONEY.recurring, without_rate: usd(150000) } } });
    expect(await screen.findByText("Not counted here, because there is no exchange rate: USD 1,500")).toBeVisible();
    expect(await kpi("Comes back every month")).toHaveTextContent("without USD 1,500, which has no exchange rate");
  });

  it("names the support share's own when the period collected none of it", async () => {
    open({ money: { ...OVERVIEW_MONEY, recurring: { ...OVERVIEW_MONEY.recurring, without_rate: [{ currency: "USD", amount_minor: 150000, exponent: 2 }] } } });
    expect(await kpi("Comes back every month")).toHaveTextContent("without USD 1,500, which has no exchange rate");
    expect(screen.queryByRole("status")).toBeNull();
  });

  it("leaves the sales of the whole company out of one client's week", async () => {
    open({ client: { id: "c1", name: "Sample Client 01" } });
    const week = await card("What changed this week");
    expect(week.getByText(/We collected/)).toBeVisible();
    expect(week.queryByText(/demo/)).toBeNull();
  });

  it("does not say that nothing needs you when nothing was looked at", async () => {
    open({ attention: { as_of: "2026-12-27", hidden: ["money", "client_health", "backups"], items: [] } });
    const needs = await card("Needs you");
    expect(needs.getByText("Nothing was looked at.")).toBeVisible();
    expect(needs.queryByText("Nothing needs you today.")).toBeNull();
  });

  it("tells the late invoices of one client apart by their numbers", async () => {
    const late = OVERVIEW_REPORT.attention.items.find((item) => item.code === "invoice_late")!;
    const [one] = late.rows as Extract<AttentionItem, { code: "invoice_late" }>["rows"];
    open(attention({ code: "invoice_late", count: 21, rows: [{ ...one!, invoice: "INV-1" }, { ...one!, invoice: "INV-2" }] }));
    expect((await card("Needs you")).getByRole("listitem")).toHaveTextContent(/· INV-1 · .*· INV-2 · .*and 19 more/);
  });

  it("answers its questions in the lines under the titles", async () => {
    open();
    expect((await card("Where does our money come from?")).getByText("75% is licences paid once. 21% comes back every month.")).toBeVisible();
    expect((await card("How many clients do we depend on?")).getByText("The 3 largest bring 51% of all the money.")).toBeVisible();
    expect((await card("Is the profit growing?")).getByText("3 months of profit in a row. Only September lost money.")).toBeVisible();
    expect((await card("Are we adding clients?")).getByText("From 5 to 11 in 6 months.")).toBeVisible();
  });

  it("shows a month's loss in the table of money in and out", async () => {
    open();
    const flow = await card("Money in and out, 6 months");
    await userEvent.click(flow.getByRole("radio", { name: "Table" }));
    expect(row(flow, "Sep")).toEqual(["Sep", "EGP9,500", "EGP12,350", "EGP−2,850"]);
  });

  it("draws a week without a report as not measured, never as zero", async () => {
    const [first, ...rest] = OVERVIEW_REPORT.students.by_week;
    open({ students: { ...OVERVIEW_REPORT.students, by_week: [{ ...first!, active_30d: null, active_7d: null, measured: 0 }, ...rest] } });
    const students = await card("Active students");
    await userEvent.click(students.getByRole("radio", { name: "Table" }));
    expect(row(students, "8 Nov")).toEqual(["8 Nov", "Not measured", "Not measured"]);
  });

  it("gives one client no share of the company's expenses", async () => {
    open({ client: { id: "c1", name: "Sample Client 01" }, money: { ...OVERVIEW_MONEY, expenses: null, profit: null, profit_why: "company_wide", by_month: OVERVIEW_MONEY.by_month.map((one) => ({ ...one, expenses_minor: null, profit_minor: null, rates_missing: null })) } });
    expect(await kpi("Expenses")).toHaveTextContent("Only for all clients together.");
    expect((await card("Money in and out, 6 months")).getByText("Expenses belong to the whole company, so they are not here for one client.")).toBeVisible();
    expect(screen.queryByRole("region", { name: "Is the profit growing?" })).toBeNull();
  });

  it("is refused without clients.business_metrics", async () => {
    const { fetch } = open({}, ["finance.view"]);
    expect(await screen.findByText("You don't have access to this page")).toBeVisible();
    expect(requestsOf(fetch).some((line) => line.includes("/api/reports/"))).toBe(false);
  });
});
