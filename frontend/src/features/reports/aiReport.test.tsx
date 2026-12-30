import { cleanup, screen, waitFor, within } from "@testing-library/react";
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
    expect(screen.getByText("3 clients on Khatwa AI, 3 sent their numbers this week.")).toBeVisible();
  });

  const inLanguage = (language: "en" | "ar", changes: Partial<AiReport>) => renderApp("/reports/khatwa-ai", { ...meWith(...MAY), language }, (_request, url) =>
    Response.json(url.pathname === "/api/reports/khatwa-ai/" ? { ...AI_REPORT, ...changes } : { results: [], count: 0, next: null, previous: null }));
  const plain = () => document.body.textContent!.replace(/[\u2066-\u2069]/g, "");
  const ONE = { id: "c1", name: "Sample Client 01" };

  it.each([
    [0, 12, "12 عميل على Khatwa AI، ومحدش بعت أرقامه الأسبوع ده.", "كل الأرصدة"],
    [1, 1, "عميل واحد على Khatwa AI، وبعت أرقامه الأسبوع ده.", null],
    [1, 12, "12 عميل على Khatwa AI، منهم واحد بعت أرقامه الأسبوع ده.", "Client 0 "],
    [2, 12, "12 عميل على Khatwa AI، منهم اتنين بعتوا أرقامهم الأسبوع ده.", "اتنين هيخلصوا قبل ما يتجددوا."],
    [3, 12, "12 عميل على Khatwa AI، منهم 3 بعتوا أرقامهم الأسبوع ده.", "3 هيخلصوا قبل ما يتجددوا."],
    [11, 12, "12 عميل على Khatwa AI، منهم 11 بعتوا أرقامهم الأسبوع ده.", "11 هيخلصوا قبل ما يتجددوا."],
  ])("counts in Arabic: %i of %i", async (n, subscribed, source, ending) => {
    const [soon, lasts] = [AI_REPORT.minutes_left.clients![0]!, AI_REPORT.minutes_left.clients![1]!];
    const clients = Array.from({ length: 12 }, (_, index) => ({ ...(index < n ? soon : lasts), client: { id: `k${index}`, name: `Client ${index}` } }));
    inLanguage("ar", { subscribed, measured: n, minutes_left: { why: null, clients } });
    await screen.findByText(/الأسبوع ده/);
    for (const text of [source, ending]) if (text) expect(plain()).toContain(text);
  });

  it.each([
    ["en", 1, "Compares the one client that was live in both periods"], ["en", 2, "Compares 2 clients that were live in both periods"], ["en", 11, "Compares 11 clients that were live in both periods"],
    ["ar", 1, "مقارنة على عميل واحد كان لايف في الفترتين"], ["ar", 2, "مقارنة على عميلين كانوا لايف في الفترتين"], ["ar", 3, "مقارنة على 3 عملاء كانوا لايف في الفترتين"], ["ar", 11, "مقارنة على 11 عميل كانوا لايف في الفترتين"],
  ] as const)("says which clients the change is of (%s, %i)", async (language, compared_clients, line) => {
    inLanguage(language, { minutes: { ...AI_REPORT.minutes, compared_clients }, attempts: { ...AI_REPORT.attempts, compared_clients } });
    await waitFor(() => expect(plain().split(line)).toHaveLength(3)); // under the minutes and under the attempts
  });

  it("shows no comparison when no client was live in both periods, and no such line for one client or an older server", async () => {
    open({ minutes: { ...AI_REPORT.minutes, change_bp: null, compared_clients: 0 } });
    expect(await kpi("Minutes used")).toHaveTextContent(/^Minutes used9,840Nothing to compare with$/);
    cleanup();
    open({ client: ONE, minutes: { ...AI_REPORT.minutes, compared_clients: 1 } });
    expect(await kpi("Minutes used")).toHaveTextContent(/18%vs November$/);
    cleanup();
    open();
    expect(await kpi("Minutes used")).toHaveTextContent(/18%vs November$/);
  });

  it.each([
    ["en", "Per client and provider", "—Not counted in this period: a trial, our own, archived, or not live yet. Only its money is here."],
    ["ar", "لكل عميل ومزوّد", "—مش محسوب في الفترة دي: لسه في التجربة، أو بتاعنا، أو متأرشف، أو لسه ما بقاش لايف. فلوسه بس اللي هنا."],
  ] as const)("keeps the money of a client that is not counted, with a dash for each of its numbers (%s)", async (language, title, dash) => {
    const [first, ...rest] = AI_REPORT.by_client;
    inLanguage(language, { by_client: [...rest, { ...first!, counted: false, minutes: null, attempts: null, students: null, score: null }] });
    const cells = row(await card(title), first!.client.name);
    expect(cells.slice(1, 5)).toEqual(Array(4).fill(dash));
    expect(cells.slice(5).join(" ")).toMatch(/\$/);
  });

  it.each([
    ["en", "This client is not counted in the company's numbers: it is still a trial, it is our own, or it is archived. Only its money is counted.", "Its students and use are counted from", "5 Oct 2026."],
    ["ar", "العميل ده مش محسوب في أرقام الشركة: لسه في التجربة، أو بتاعنا، أو متأرشف. فلوسه بس هي المحسوبة.", "طلابه واستخدامه محسوبين من", "5 أكتوبر 2026."],
  ] as const)("says whether the one client is counted, and since when (%s)", async (language, note, since, day) => {
    inLanguage(language, { client: { ...ONE, counted: false, counted_from: null } });
    expect((await screen.findByRole("note")).textContent).toBe(note);
    cleanup();
    inLanguage(language, { client: { ...ONE, counted: true, counted_from: "2026-10-05" } });
    await waitFor(() => expect(plain()).toContain(`${since} ${day}`));
    expect(screen.queryByRole("note")).toBeNull();
    cleanup();
    inLanguage(language, { client: ONE });
    await screen.findByRole("table", { name: language === "ar" ? "لكل عميل ومزوّد" : "Per client and provider" }); // not any region: the toasts' one is there before the numbers are
    expect(plain()).not.toContain(since);
    expect(screen.queryByRole("note")).toBeNull();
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
    expect(screen.getByRole("region", { name: "When do the minutes run out?" })).toHaveTextContent("Bluebird Tutors runs out around 4 Jan, before it renews: offer it a top-up.");
    await userEvent.click(left.getByRole("radio", { name: "Table" }));
    expect(row(left, "Bluebird Tutors")).toEqual(["Bluebird Tutors", "2,580", "10,000", "4 Jan", "10 Jan 2027"]);
    expect(row(left, "Sample Client 03")[3]).toBe("Lasts");
  });

  it("says that a balance has run out when it is empty or its day has passed", async () => {
    const [one, two, three] = AI_REPORT.minutes_left.clients!;
    open({ minutes_left: { why: null, clients: [{ ...two!, runs_out_on: "2020-01-01" }, { ...three!, left_ms: 0, runs_out_on: null }, { ...one!, runs_out_on: "2099-01-04" }] } });
    const left = await card("When do the minutes run out?");
    expect(screen.getByRole("region", { name: "When do the minutes run out?" })).toHaveTextContent("2 clients have run out: offer them a top-up. Bluebird Tutors runs out around 4 Jan, before it renews: offer it a top-up.");
    await userEvent.click(left.getByRole("radio", { name: "Table" }));
    expect(row(left, "Sample Client 03")[3]).toBe("Has run out");
  });

  it("tells one client that does not use it from having no client on it", async () => {
    open({ client: { id: "c5", name: "Sample Client 05" }, subscribed: 0, measured: 0, by_client: [] });
    expect(await screen.findByText("Sample Client 05 does not use Khatwa AI")).toBeVisible();
    expect(screen.getByText("It shows here after Khatwa AI is turned on for it and its students record.")).toBeVisible();
  });

  const NOT_USED = { en: "Sample Client 05 does not use Khatwa AI", ar: "Sample Client 05 مش بيستخدم Khatwa AI" };
  const ARCHIVED = { en: "It is archived, and there is nothing of its Khatwa AI in this period.", ar: "العميل ده متأرشف، ومفيش له حاجة على Khatwa AI في الفترة دي." };
  const NOTHING = { en: "There is nothing of its Khatwa AI in this period.", ar: "مفيش له حاجة على Khatwa AI في الفترة دي." };
  const TURN_ON = { en: "It shows here after Khatwa AI is turned on for it and its students record.", ar: "هيظهر هنا لما تشغّل له Khatwa AI وطلابه يسجّلوا." };
  it.each([
    ["archived, among others", ["c1"], true, ARCHIVED], ["archived, and the only one", [], true, ARCHIVED],
    ["a reader who may not list the clients", [], false, NOTHING], ["a trial", ["c5"], true, TURN_ON],
  ] as const)("says only what it knows of a client without Khatwa AI: %s", async (_case, listed, mayList, text) => {
    const empty = { ...AI_REPORT, client: { id: "c5", name: "Sample Client 05", counted: false, counted_from: null }, subscribed: 0, measured: 0, by_client: [] };
    for (const language of ["en", "ar"] as const) { // the list of clients never holds an archived one
      renderApp("/reports/khatwa-ai?client=c5", { ...meWith(...MAY, ...(mayList ? ["clients.view"] : [])), language }, (_request, url) => Response.json(url.pathname === "/api/reports/khatwa-ai/" ? empty
        : { results: url.pathname === "/api/clients/" ? listed.map((id) => ({ id, name: `Sample Client 0${id.slice(1)}`, status: "active" })) : [], count: 0, next: null, previous: null }));
      await waitFor(() => expect(plain()).toContain(`${NOT_USED[language]}${text[language]}`));
      expect(screen.getByRole("note")).toBeVisible();
      cleanup();
    }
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
    expect(await screen.findByText("No live client uses Khatwa AI")).toBeVisible();
    expect(screen.getByText("A live client shows here after Khatwa AI is turned on for it and its students record.")).toBeVisible();
  });

  it.each(MAY)("is refused without %s", async (missing) => {
    const { fetch } = open({}, MAY.filter((one) => one !== missing));
    expect(await screen.findByText("You don't have access to this page")).toBeVisible();
    expect(requestsOf(fetch).some((line) => line.includes("/api/reports/"))).toBe(false);
  });
});
