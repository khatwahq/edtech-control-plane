import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { meWith, requestsOf } from "@/test/api";
import { renderApp } from "@/test/renderApp";
import { AI_REPORT } from "@/test/reports";

import type { AiReport } from "./reportsApi";

const MAY = ["clients.business_metrics", "aireviewer.view", "aireviewer.costs"];
const open = (changes: Partial<AiReport> = {}, permissions = MAY, path = "/reports/khatwa-ai") => renderApp(path, meWith(...permissions), (_request, url) =>
  Response.json(url.pathname === "/api/reports/khatwa-ai/" ? { ...AI_REPORT, ...changes } : { results: [], count: 0, next: null, previous: null }));
const card = async (name: string) => within(await screen.findByRole("region", { name }));
const kpi = (name: string) => screen.findByRole("group", { name });
const row = (region: ReturnType<typeof within>, name: string) => [...region.getByRole("rowheader", { name }).closest("[role=row]")!.children].map((cell) => cell.textContent);

describe("Reports, Khatwa AI", () => {
  it("shows the use, the students and the margin, and who sent numbers", async () => {
    open();
    expect(await kpi("Minutes used")).toHaveTextContent(/9,840.*18%vs November/);
    expect(await kpi("Students who used it")).toHaveTextContent("92027% of the active ones at its clients, in 30 days");
    expect(await kpi("Our margin")).toHaveTextContent("73%$693 of $950");
    expect(screen.getByText("3 clients on Khatwa AI, 3 sent its numbers this week.")).toBeVisible();
  });

  it("names the quietest weekday", async () => {
    open();
    expect((await card("Minutes each day")).getByText("About 6 attempts a minute. Friday is the quietest day.")).toBeVisible();
  });

  it("does not name one when some weekday was seen only once", async () => {
    open({ by_day: AI_REPORT.by_day.slice(0, 10) });
    expect((await card("Minutes each day")).getByText("About 6 attempts a minute.")).toBeVisible();
  });

  it("goes by month when the period is too long for days", async () => {
    open({ by_day: [] });
    const months = await card("Minutes each month");
    await userEvent.click(months.getByRole("radio", { name: "Table" }));
    expect(row(months, "Jul")).toEqual(["Jul", "Not measured", "Not measured"]);
    expect(row(months, "Dec")).toEqual(["Dec", "9,840", "59,040"]);
  });

  it("puts each client's use beside its cost by provider, only the providers that charged", async () => {
    open();
    const table = await card("Per client and provider");
    expect(table.getAllByRole("columnheader").map((head) => head.textContent)).toEqual(["Client", "Minutes", "Attempts", "Students", "Score", "Azure", "DeepSeek", "Server", "Revenue", "Profit", "Margin"]);
    expect(row(table, "Bluebird Tutors")).toEqual(["Bluebird Tutors", "7,420", "44,520", "610", "73", "$161", "$14", "$12", "$400", "$213", "53%"]);
    expect(row(table, "Total")).toEqual(["Total", "9,840", "59,040", "920", "72", "$214", "$19", "$24", "$950", "$693", "73%"]);
  });

  it("keeps the use and says why the money is missing when the service does not answer", async () => {
    open({ money: { why: "ai_reviewer_network", currency: "USD", exponent: 6, incomplete: [], totals: null, clients: null }, minutes_left: { why: "ai_reviewer_network", clients: null }, by_client: AI_REPORT.by_client.map((one) => ({ ...one, money: null })) });
    expect(await kpi("Our margin")).toHaveTextContent("Not measuredThe AI service could not be reached.");
    const table = await card("Per client and provider");
    expect(row(table, "Bluebird Tutors")).toEqual(["Bluebird Tutors", "7,420", "44,520", "610", "73"]);
    expect(table.getByText("The AI service could not be reached. So the money is not shown.")).toBeVisible();
    expect((await card("When do the minutes run out?")).getByText("The AI service could not be reached.")).toBeVisible();
  });

  it("says why a total is not the whole story", async () => {
    open({ money: { ...AI_REPORT.money, incomplete: ["no_plan"], totals: { ...AI_REPORT.money.totals!, profit_micro: null, margin_bp: null } } });
    expect(await kpi("Our margin")).toHaveTextContent("Not measuredThe table below says what is missing");
    const table = await card("Per client and provider");
    expect(table.getByText(/has no subscription recorded/)).toBeVisible();
    expect(row(table, "Total").slice(-2)).toEqual(["Not measured", "Not measured"]);
  });

  it("warns about the balance that ends before it renews", async () => {
    open();
    const left = await card("When do the minutes run out?");
    expect(left.getByText("Bluebird Tutors runs out around 4 Jan, before it renews: offer it a top-up.")).toBeVisible();
    await userEvent.click(left.getByRole("radio", { name: "Table" }));
    expect(row(left, "Bluebird Tutors")).toEqual(["Bluebird Tutors", "2,580", "10,000", "4 Jan", "10 Jan 2027"]);
    expect(row(left, "Sample Client 03")[3]).toBe("Lasts");
  });

  it("says that a balance has run out when it is empty or its day has passed", async () => {
    const [one, two, three] = AI_REPORT.minutes_left.clients!;
    open({ minutes_left: { why: null, clients: [{ ...two!, runs_out_on: "2020-01-01" }, { ...three!, left_ms: 0, runs_out_on: null }, { ...one!, runs_out_on: "2099-01-04" }] } });
    const left = await card("When do the minutes run out?");
    expect(left.getByText("2 clients have run out: offer them a top-up. Bluebird Tutors runs out around 4 Jan, before it renews: offer it a top-up.")).toBeVisible();
    await userEvent.click(left.getByRole("radio", { name: "Table" }));
    expect(row(left, "Sample Client 03")[3]).toBe("Has run out");
  });

  it("tells one client that does not use it from having no client on it", async () => {
    open({ client: { id: "c5", name: "Sample Client 05" }, subscribed: 0, measured: 0, by_client: [] });
    expect(await screen.findByText("Sample Client 05 does not use Khatwa AI")).toBeVisible();
    expect(screen.getByText("It shows here after Khatwa AI is turned on for it and its students record.")).toBeVisible();
  });

  it("says that a client is archived when the list of clients says so", async () => {
    const empty = { ...AI_REPORT, client: { id: "c5", name: "Sample Client 05" }, subscribed: 0, measured: 0, by_client: [] };
    renderApp("/reports/khatwa-ai?client=c5", meWith(...MAY, "clients.view"), (_request, url) => Response.json(url.pathname === "/api/reports/khatwa-ai/" ? empty
      : url.pathname === "/api/clients/" ? { results: [{ id: "c5", name: "Sample Client 05", status: "archived" }], count: 1, next: null, previous: null } : { results: [], count: 0, next: null, previous: null }));
    expect(await screen.findByText("Sample Client 05 is archived")).toBeVisible();
  });

  it("answers whether a minute gets cheaper from the months that are known", async () => {
    const [first, ...rest] = AI_REPORT.provider_cost_per_minute;
    open({ provider_cost_per_minute: [{ ...first!, micro_usd: null }, ...rest] });
    expect((await card("Is a minute getting cheaper for us?")).getByText("Yes: from 3.2 to 2.6 cents in 5 months.")).toBeVisible();
  });

  it("names the questions no platform answers yet", async () => {
    open();
    expect((await card("Not known yet")).getAllByRole("listitem").map((item) => item.textContent)).toEqual(["Do the students who use it do better in exams?", "How are the students' scores spread?", "Do the students come back to it?"]);
  });

  it("is empty when no client uses it", async () => {
    open({ subscribed: 0, measured: 0, by_client: [] });
    expect(await screen.findByText("No client uses Khatwa AI yet")).toBeVisible();
  });

  it.each(MAY)("is refused without %s", async (missing) => {
    const { fetch } = open({}, MAY.filter((one) => one !== missing));
    expect(await screen.findByText("You don't have access to this page")).toBeVisible();
    expect(requestsOf(fetch).some((line) => line.includes("/api/reports/"))).toBe(false);
  });
});
