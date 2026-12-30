import { cleanup, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { meWith, requestsOf } from "@/test/api";
import { renderApp } from "@/test/renderApp";
import { SALES_REPORT } from "@/test/reports";

import type { SalesReport } from "./reportsApi";

const open = (changes: Partial<SalesReport> = {}, permissions = ["crm.view"], path = "/reports/sales") => renderApp(path, meWith(...permissions), (_request, url) =>
  Response.json(url.pathname === "/api/reports/sales/" ? { ...SALES_REPORT, ...changes } : { results: [], count: 0, next: null, previous: null }));
const card = async (name: string) => within(await screen.findByRole("region", { name }));
const kpi = (name: string) => screen.findByRole("group", { name });
const row = (region: ReturnType<typeof within>, name: string) => [...region.getByRole("rowheader", { name }).closest("[role=row]")!.children].map((cell) => cell.textContent);
const table = async (region: ReturnType<typeof within>) => userEvent.click(region.getByRole("radio", { name: "Table" }));

describe("Reports, CRM sales", () => {
  it("shows what came in, what was won and what is open", async () => {
    open();
    expect(await kpi("New leads")).toHaveTextContent(/^New leads64.*12%/);
    expect(await kpi("Won")).toHaveTextContent(/^Won9.*29%/);
    expect(await kpi("Conversion")).toHaveTextContent("14%9 of the 64 that came in");
    expect(await kpi("Worth of the open leads")).toHaveTextContent("EGP 480,00016 leads open");
    expect(screen.getByText("From the CRM: every lead is counted.")).toBeVisible();
  });

  it("says when the report is of the reader's own leads", async () => {
    open({ scope: "own" });
    expect(await screen.findByText("From the CRM: your own leads only.")).toBeVisible();
  });

  it("has no client filter, and does not send a client that the link carries", async () => {
    const { fetch } = open({}, ["crm.view"], "/reports/sales?client=c1");
    await kpi("New leads");
    expect(screen.queryByRole("combobox", { name: /client/i })).toBeNull();
    expect(requestsOf(fetch).filter((line) => line.includes("/api/reports/sales/")).every((line) => !line.includes("client"))).toBe(true);
  });

  it("shows the sources of each month, and names the one that brings the most", async () => {
    open();
    const arrivals = await card("How many leads come in, and from where?");
    expect(arrivals.getByText("From 6 in July to 16 in December. Facebook brings the most.")).toBeVisible();
    await table(arrivals);
    expect(row(arrivals, "Dec")).toEqual(["Dec", "6", "4", "3", "3"]);
  });

  it("points at the step where the most leads stop, not at the smallest share", async () => {
    open();
    const funnel = await card("Where do the leads drop out?");
    expect(funnel.getByText("Most stop between “Contacted” and “Demo booked”: 53% went on.")).toBeVisible();
    await table(funnel);
    expect(row(funnel, "New")).toEqual(["New", "64", "—"]);
  });

  it("expects by the measured chance, and says so when it is not known", async () => {
    open();
    expect((await card("What can we expect from the open leads?")).getByText("About EGP 145,000 of the EGP 480,000 that is open, by each stage's chance.")).toBeVisible();
  });

  it("gives no expected total while a stage's chance is not known", async () => {
    const [first, ...rest] = SALES_REPORT.forecast.stages;
    open({ forecast: { ...SALES_REPORT.forecast, expected_minor: null, stages: [{ ...first!, chance_bp: null, expected_minor: null }, ...rest] } });
    const forecast = await card("What can we expect from the open leads?");
    expect(forecast.getByText("Not known yet: a stage's chance needs 10 leads that reached it and ended.")).toBeVisible();
    await table(forecast);
    expect(row(forecast, "New")).toEqual(["New", "4", "90,000", "Not measured", "Not measured"]);
  });

  it("lists the leads that stand still, each with its page, and counts those it does not name", async () => {
    open({ stuck: { ...SALES_REPORT.stuck, count: 9, without_rate: [{ currency: "USD", amount_minor: 90000, exponent: 2 }] } });
    const stuck = await card("Which leads are stuck?");
    expect(stuck.getByRole("link", { name: "Sample Prospect 04" })).toHaveAttribute("href", "/crm/leads/l04");
    expect(row(stuck, "Total")).toEqual(["Total", "", "", "9", "EGP 145,000 + USD 900", ""]);
    expect(stuck.getByText("5 more are stuck. The total counts them.")).toBeVisible();
  });

  it.each([
    [0, ["0 عميل محتمل مفتوح"]],
    [1, ["عميل محتمل واحد مفتوح", "فيه واحد كمان واقف، ومحسوب في الإجمالي.", "23 يوم في المجموع، للعميل الوحيد اللي اتكسب.", "مادة تانية"]],
    [2, ["عميلين محتملين مفتوحين", "فيه اتنين كمان واقفين، ومحسوبين في الإجمالي.", "23 يوم في المجموع، متوسط عميلين محتملين اتكسبوا.", "مادتين تانيين"]],
    [3, ["3 عملاء محتملين مفتوحين", "فيه 3 كمان واقفين، ومحسوبين في الإجمالي.", "23 يوم في المجموع، متوسط 3 عملاء محتملين اتكسبوا.", "مواد تانية (3)"]],
    [11, ["11 عميل محتمل مفتوح", "فيه 11 كمان واقفين، ومحسوبين في الإجمالي.", "23 يوم في المجموع، متوسط 11 عميل محتمل اتكسبوا.", "مواد تانية (11)"]],
  ])("counts in Arabic: %i", async (n, texts) => {
    const { stuck, subjects } = SALES_REPORT;
    const body: SalesReport = { ...SALES_REPORT, open: { ...SALES_REPORT.open, count: n }, stage_days: { ...SALES_REPORT.stage_days, leads: n }, stuck: { ...stuck, count: stuck.rows.length + n },
      subjects: { ...subjects, others: { ...subjects.others, subjects: n, count: n } } };
    renderApp("/reports/sales", { ...meWith("crm.view"), language: "ar" }, (_request, url) =>
      Response.json(url.pathname === "/api/reports/sales/" ? body : { results: [], count: 0, next: null, previous: null }));
    await screen.findByText(texts[0]!);
    const page = document.body.textContent!.replace(/[\u2066-\u2069]/g, "");
    for (const text of texts) expect(page).toContain(text);
  });

  it("says why leads are lost, and after which stage", async () => {
    open();
    const lost = await card("Why do we lose them?");
    expect(lost.getByText("“Price” is 43% of the losses, most of it from “Offer sent”.")).toBeVisible();
    await table(lost);
    expect(row(lost, "Price")).toEqual(["Price", "1", "1", "4", "6"]);
  });

  it("names a subject as the best only when enough leads have it", async () => {
    open({ subjects: { rows: [{ name: "Physics", count: 1, share_bp: 156, won: 1, won_bp: 10_000 }, ...SALES_REPORT.subjects.rows], others: { subjects: 0, count: 0, won: 0, won_bp: null } } });
    expect((await card("Which teachers close the most?")).getByText("English closes 21%, the most of those with 5 leads or more.")).toBeVisible();
  });

  it("shows what the clients of each source paid only to a reader of the revenue", async () => {
    open();
    expect(row(await card("Which source is worth it?"), "Referral")).toEqual(["Referral", "18", "11", "5", "28%", "18", "EGP52,000"]);
  });

  it("shows a payment without an exchange rate beside the pounds of its source, not as zero", async () => {
    const left = [{ currency: "USD", amount_minor: 90000, exponent: 2 }];
    const [first, ...rest] = SALES_REPORT.sources.rows;
    open({ sources: { ...SALES_REPORT.sources, rows: [{ ...first!, collected_minor: 0, without_rate: left }, ...rest.map((one) => ({ ...one, without_rate: [] }))], total: { ...SALES_REPORT.sources.total, without_rate: left } } });
    const sources = await card("Which source is worth it?");
    expect(sources.getByText("“Referral” brought the most in pounds so far: EGP 52,000.")).toBeVisible(); // the dollars may well be more
    expect(row(sources, "Facebook").at(-1)).toBe("USD 900");
    expect(row(sources, "Total").at(-1)).toBe("EGP 110,500 + USD 900");
    expect(sources.getByText("An amount without an exchange rate stands beside the pounds and is not added to them.")).toBeVisible();
  });

  it("leaves the money of the sources out without that permission", async () => {
    const none = <T extends object>(one: T) => ({ ...one, collected_minor: null });
    open({ sources: { collected: { hidden: true }, rows: SALES_REPORT.sources.rows.map(none), total: none(SALES_REPORT.sources.total) } });
    const sources = await card("Which source is worth it?");
    expect(sources.queryByRole("columnheader", { name: "Paid so far" })).toBeNull();
    expect(sources.getByText("What the clients paid needs the revenue permission.")).toBeVisible();
  });

  it.each([
    ["en", "What do they want to buy?", "Table", "Most of them ask about Lifetime.", ["Lifetime", "Lifetime deal", "Monthly", "Yearly", "Monthly Gold", "Exams", "Not decided yet"]],
    ["ar", "عايزين يشتروا إيه؟", "جدول", "أغلبهم بيسأل عن مدى الحياة.", ["مدى الحياة", "اشتراك مدى الحياة", "شهري", "سنوي", "Monthly Gold", "Exams", "لسه ما قررش"]],
  ] as const)("says our own kinds of plan in the reader's language, and a package's own name as it was typed (%s)", async (language, title, asTable, most, names) => {
    const packages = ["Lifetime", "Lifetime deal", "monthly", "Yearly", "Monthly Gold", "Exams", null].map((name, index) => ({ ...SALES_REPORT.packages[0]!, name, count: index === 0 ? 40 : 10 - index }));
    const show = (shown: typeof packages) => renderApp("/reports/sales", { ...meWith("crm.view"), language }, (_request, url) =>
      Response.json(url.pathname === "/api/reports/sales/" ? { ...SALES_REPORT, packages: shown } : { results: [], count: 0, next: null, previous: null }));
    const wanted = async () => within(await screen.findByRole("region", { name: title }));
    const plain = () => screen.getByRole("region", { name: title }).textContent!.replace(/[\u2066-\u2069]/g, "");
    show(packages);
    const all = await wanted();
    expect(plain()).toContain(most);
    await userEvent.click(all.getByRole("radio", { name: asTable }));
    expect(all.getAllByRole("rowheader").map((cell) => cell.textContent)).toEqual(names);
    cleanup();
    show(packages.slice(0, 5)); // few enough for each to have its own line beside the ring
    const legend = await wanted();
    for (const name of names.slice(0, 5)) expect(legend.getByText(name)).toBeVisible();
  });

  it("names the questions that no lead has a field for", async () => {
    open();
    expect((await card("Not known yet")).getAllByRole("listitem")).toHaveLength(2);
  });

  it("is empty when there is no lead at all", async () => {
    const none = { count: 0, previous: 0, change_bp: null };
    open({ new: none, won: none, lost: { count: 0, reasons: [] }, open: { ...SALES_REPORT.open, count: 0 } });
    expect(await screen.findByText("No lead here yet")).toBeVisible();
  });

  it("is refused without a CRM permission", async () => {
    const { fetch } = open({}, ["clients.business_metrics"]);
    expect(await screen.findByText("You don't have access to this page")).toBeVisible();
    expect(requestsOf(fetch).some((line) => line.includes("/api/reports/"))).toBe(false);
  });
});
