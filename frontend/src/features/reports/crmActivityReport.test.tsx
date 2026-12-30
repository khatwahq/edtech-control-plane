import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { meWith, requestsOf } from "@/test/api";
import { renderApp } from "@/test/renderApp";
import { CRM_ACTIVITY_REPORT } from "@/test/reports";

import type { CrmActivityReport } from "./reportsApi";

const open = (changes: Partial<CrmActivityReport> = {}, permissions = ["crm.view"], path = "/reports/crm-activity") => renderApp(path, meWith(...permissions), (_request, url) =>
  Response.json(url.pathname === "/api/reports/crm-activity/" ? { ...CRM_ACTIVITY_REPORT, ...changes } : { results: [], count: 0, next: null, previous: null }));
const card = async (name: string) => within(await screen.findByRole("region", { name }));
const kpi = (name: string) => screen.findByRole("group", { name });
const row = (region: ReturnType<typeof within>, name: string | RegExp) => [...region.getByRole("rowheader", { name }).closest("[role=row]")!.children].map((cell) => cell.textContent);
const table = async (region: ReturnType<typeof within>) => userEvent.click(region.getByRole("radio", { name: "Table" }));

describe("Reports, CRM follow-up", () => {
  it("shows the calls, who answered, the first contact and what is late", async () => {
    open();
    expect(await kpi("Calls")).toHaveTextContent(/^Calls518.*18%/);
    expect(await kpi("Answered")).toHaveTextContent("62%321 of 518 calls");
    expect(await kpi("First contact with a lead")).toHaveTextContent("3.5hours, the middle value");
    expect(await kpi("Late follow-ups")).toHaveTextContent("9Up to today");
  });

  it("says a short wait in minutes and a long one in days", async () => {
    open({ first_response: { median_minutes: 25, leads: 4, not_contacted: 0 }, sellers: [{ ...CRM_ACTIVITY_REPORT.sellers[0]!, first_response_minutes: 4 * 1440 }] });
    expect(await kpi("First contact with a lead")).toHaveTextContent("25minutes, the middle value");
    expect(row(await card("Who needs help?"), /Sample Seller 1/)[7]).toBe("4 days");
  });

  it("does not make up an answer when nobody was contacted", async () => {
    open({ first_response: { median_minutes: null, leads: 0, not_contacted: 3 }, by_speed: CRM_ACTIVITY_REPORT.by_speed.map((one) => ({ ...one, leads: 0, won: 0, won_bp: null })) });
    expect(await kpi("First contact with a lead")).toHaveTextContent("Not measuredNo new lead was contacted");
    expect((await card("Does a quick answer win more?")).getByText("3 leads not contacted yet.")).toBeVisible();
  });

  it("names the highest week", async () => {
    open();
    const weeks = await card("How much does the team work?");
    expect(weeks.getByText("The last week was the highest: 45 contacts.")).toBeVisible();
    await table(weeks);
    expect(row(weeks, "26 Dec")).toEqual(["26 Dec", "26", "16", "3"]);
  });

  it("answers whether speed wins from enough leads only", async () => {
    open();
    const speed = await card("Does a quick answer win more?");
    expect(speed.getByText("Yes: 29% are won within an hour, and 5% after a day.")).toBeVisible();
    expect(speed.getByText("22 leads waited more than a day.")).toBeVisible();
  });

  it("does not answer it from two leads", async () => {
    const [quick, ...rest] = CRM_ACTIVITY_REPORT.by_speed;
    open({ by_speed: [{ ...quick!, leads: 2, won: 2, won_bp: 10_000 }, ...rest] });
    expect((await card("Does a quick answer win more?")).getByText("Too few leads to say. The share won of each:")).toBeVisible();
  });

  it.each([
    [0, ["ولا واحد من 12 حصل لحد دلوقتي."], null],
    [1, ["عميل محتمل واحد استنى أكتر من يوم.", "عميل محتمل واحد لسه محدش كلّمه.", "واحد من 12 حصل لحد دلوقتي."], "مكالمة واحدة، مش كفاية للحكم"],
    [2, ["عميلين محتملين استنوا أكتر من يوم.", "عميلين محتملين لسه محدش كلّمهم.", "اتنين من 12 حصلوا لحد دلوقتي."], "مكالمتين، مش كفاية للحكم"],
    [3, ["3 عملاء محتملين استنوا أكتر من يوم.", "3 عملاء محتملين لسه محدش كلّمهم.", "3 من 12 حصلوا لحد دلوقتي."], "3 مكالمات، مش كفاية للحكم"],
    [11, ["11 عميل محتمل استنوا أكتر من يوم.", "11 عميل محتمل لسه محدش كلّمهم.", "11 من 12 حصلوا لحد دلوقتي."], "ردّوا على 50% من 11 مكالمة"],
  ])("counts in Arabic: %i", async (n, texts, cell) => {
    const { first_response, by_speed, demos, call_times } = CRM_ACTIVITY_REPORT;
    const body: CrmActivityReport = { ...CRM_ACTIVITY_REPORT, first_response: { ...first_response, not_contacted: n }, by_speed: by_speed.map((one) => (one.speed === "over_24h" ? { ...one, leads: n } : one)),
      demos: [{ ...demos[0]!, booked: 12, held: n }], call_times: { ...call_times, rows: call_times.rows.map((one, index) => (index === 0 && n > 0 ? { ...one, calls: n, answered_bp: n < 5 ? null : 5000 } : one)) } };
    renderApp("/reports/crm-activity", { ...meWith("crm.view"), language: "ar" }, (_request, url) =>
      Response.json(url.pathname === "/api/reports/crm-activity/" ? body : { results: [], count: 0, next: null, previous: null }));
    const bare = (text: string | null) => (text ?? "").replace(/[\u2066-\u2069]/g, "");
    await waitFor(() => expect(bare(document.body.textContent)).toContain(texts.at(-1)));
    for (const text of texts) expect(bare(document.body.textContent)).toContain(text);
    if (cell) expect(screen.getAllByRole("img").map((one) => bare(one.getAttribute("aria-label"))).filter((label) => label.endsWith(cell))).toHaveLength(1);
  });

  it("names the best time to call, from Saturday on, and leaves a time with too few calls open", async () => {
    const rows = CRM_ACTIVITY_REPORT.call_times.rows.map((one) => (one.weekday === 5 && one.hour === 10 ? { ...one, calls: 2, answered_bp: null } : one));
    open({ call_times: { ...CRM_ACTIVITY_REPORT.call_times, rows } });
    const times = await card("When is the best time to call?");
    expect(times.getByText("Tuesday, from 6 pm: 78% answer.")).toBeVisible();
    expect(times.getByRole("img", { name: "Saturday, 10 am: 2 calls, too few to say" })).toBeVisible();
    expect(times.getByRole("img", { name: "Tuesday, 6 pm: 78% of 14 calls answered" })).toBeVisible();
    await table(times);
    expect(times.getAllByRole("rowheader").map((one) => one.textContent)).toEqual(["Saturday", "Sunday", "Monday", "Tuesday", "Wednesday", "Thursday"]);
    expect(row(times, "Saturday").slice(0, 3)).toEqual(["Saturday", "—", "52%"]);
  });

  it("names no best time when only one time has enough calls", async () => {
    const one = CRM_ACTIVITY_REPORT.call_times.best!;
    open({ call_times: { ...CRM_ACTIVITY_REPORT.call_times, rows: [one] } });
    const times = await card("When is the best time to call?");
    expect(times.getByText("Only one time has enough calls, so there is nothing to compare it with.")).toBeVisible();
    expect(times.queryByText(/answer\.$/)).toBeNull();
  });

  it("keeps the scale of a share when every month is at zero", async () => {
    open({ on_time: CRM_ACTIVITY_REPORT.on_time.map((one) => ({ ...one, on_time: 0, bp: 0 })) });
    const months = await card("Are follow-ups done on time?");
    expect(months.getByText("100")).toBeInTheDocument();
    expect(months.getByText("50")).toBeInTheDocument();
  });

  it("says how many contacts it takes", async () => {
    open();
    expect((await card("How many contacts does it take to win?")).getByText("Most took 5 or more. Nobody was won with one or two.")).toBeVisible();
  });

  it("names a seller only when clearly slower than the others", async () => {
    open();
    const sellers = await card("Who needs help?");
    expect(sellers.getByText("Sample Seller 3 makes the first contact after 9 hours, and wins the least.")).toBeVisible();
    expect(row(sellers, /Sample Seller 1/).slice(1)).toEqual(["248", "66%", "112", "15", "5", "33%", "4.1 hours", "3"]);
  });

  it("names nobody when they are close", async () => {
    open({ sellers: CRM_ACTIVITY_REPORT.sellers.map((one) => ({ ...one, first_response_minutes: 200 })) });
    expect((await card("Who needs help?")).queryByText(/makes the first contact/)).toBeNull();
  });

  it("puts no answer and busy together", async () => {
    open();
    const ends = await card("How do the calls end?");
    expect(ends.getByText("38% got no answer. 27% turned out interested.")).toBeVisible();
    await table(ends);
    expect(row(ends, "No answer or busy")).toEqual(["No answer or busy", "197"]);
  });

  it("compares the months of follow-ups, and the demos booked with those that happened", async () => {
    open();
    expect((await card("Are follow-ups done on time?")).getByText("84% in December, the best month. The worst was October.")).toBeVisible();
    expect((await card("Do the booked demos happen?")).getByText("24 of 31 happened so far.")).toBeVisible();
  });

  it("is empty when nothing was logged", async () => {
    open({ sellers: [], overdue: { count: 0 }, by_week: CRM_ACTIVITY_REPORT.by_week.map((one) => ({ ...one, calls: 0, whatsapp: 0, meetings: 0 })), demos: CRM_ACTIVITY_REPORT.demos.map((one) => ({ ...one, booked: 0, held: 0 })) });
    expect(await screen.findByText("Nothing was logged yet")).toBeVisible();
  });

  it("is refused without a CRM permission", async () => {
    const { fetch } = open({}, ["clients.business_metrics"]);
    expect(await screen.findByText("You don't have access to this page")).toBeVisible();
    expect(requestsOf(fetch).some((line) => line.includes("/api/reports/"))).toBe(false);
  });
});
