import { cleanup, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { meWith, requestsOf } from "@/test/api";
import { renderApp } from "@/test/renderApp";
import { HEALTH_REPORT } from "@/test/reports";

import type { HealthReport } from "./reportsApi";

const MAY = ["clients.business_metrics", "finance.view"];
const open = (body: HealthReport = HEALTH_REPORT, permissions = MAY, path = "/reports/client-health") => renderApp(path, meWith(...permissions), (_request, url) =>
  Response.json(url.pathname === "/api/reports/client-health/" ? body : { results: [], count: 0, next: null, previous: null }));
const card = async (name: string) => within(await screen.findByRole("region", { name }));
const row = (region: ReturnType<typeof within>, name: string) => [...region.getByRole("rowheader", { name }).closest("[role=row]")!.children].map((cell) => cell.textContent);

describe("Reports, Client health", () => {
  it("is of one day, so it has no comparison switch", async () => {
    open();
    expect(await screen.findByText("As of 27 Dec 2026. Every change is over the 30 days before it.")).toBeVisible();
    expect(screen.getByText("Platform numbers from 9 of 11 clients. 2 sent no report and show as “Not measured”.")).toBeVisible();
    expect(screen.queryByRole("switch")).toBeNull();
    expect(screen.queryByRole("link", { name: "Money" })).toBeNull();
    expect(screen.getByRole("group", { name: "At risk" })).toHaveTextContent("At risk2A score under 55");
  });

  it("lists each client with its score, its numbers and why", async () => {
    open();
    const table = await card("All clients, those at risk first");
    expect(row(table, "Sample Academy 15")).toEqual(["Sample Academy 15", "38At risk", "540", "44", "150", "▼ down 31%", "Same day", "1 of 5", "0", "Nothing late", "Active students fell 31% in 30 days"]);
    expect(row(table, "Bluebird Tutors").slice(-2)).toEqual(["13 days late", "An invoice is late"]);
    expect(row(table, "Total (9 measured)").slice(0, 5)).toEqual(["Total (9 measured)", "", "7,940", "2,770", "4,655"]);
  });

  it.each([
    [0, "أرقام المنصات من كل الـ 11 عميل.", "الإجمالي (11 متقاسين)"],
    [1, "أرقام المنصات من 10 من 11 عميل. واحد ما بعتش تقرير، وبيظهر «مش متقاس».", "الإجمالي (10 متقاسين)"],
    [2, "أرقام المنصات من 9 من 11 عميل. اتنين ما بعتوش تقرير، وبيظهروا «مش متقاس».", "الإجمالي (9 متقاسين)"],
    [3, "أرقام المنصات من 8 من 11 عميل. 3 ما بعتوش تقرير، وبيظهروا «مش متقاس».", "الإجمالي (8 متقاسين)"],
    [10, "أرقام المنصات من واحد من 11 عميل. 10 ما بعتوش تقرير، وبيظهروا «مش متقاس».", "الإجمالي (واحد متقاس)"],
    [11, "أرقام المنصات من 0 من 11 عميل. 11 ما بعتوش تقرير، وبيظهروا «مش متقاس».", "الإجمالي (0 متقاسين)"],
  ])("counts in Arabic the clients that sent no report: %i", async (silent, source, total) => {
    renderApp("/reports/client-health", { ...meWith(...MAY), language: "ar" }, (_request, url) =>
      Response.json(url.pathname === "/api/reports/client-health/" ? { ...HEALTH_REPORT, clients: 11, measured: 11 - silent } : { results: [], count: 0, next: null, previous: null }));
    await screen.findByRole("table");
    const page = document.body.textContent!.replace(/[\u2066-\u2069]/g, "");
    for (const text of [source, total]) expect(page).toContain(text);
  });

  it("never writes a zero for a client that sent nothing", async () => {
    open();
    const cells = row(await card("All clients, those at risk first"), "Sample Client 09");
    expect(cells).toEqual(["Sample Client 09", ...Array(5).fill("Not measured"), "9 days ago", "Not measured", "Not measured", "Nothing late", "No report, so we cannot score it"]);
  });

  it("draws only the clients whose growth is known, and counts the rest", async () => {
    open();
    const growth = await card("Who is growing and who is falling?");
    expect(growth.getAllByRole("img")).toHaveLength(9);
    expect(growth.getByRole("img", { name: "Sample Client 12: growth −18%, active in the week 14%" })).toBeInTheDocument();
    expect(growth.getByText("2 clients falling, with few active students: worth a call this week.")).toBeVisible();
    expect(growth.getByText("2 clients not drawn: no growth is known for them yet.")).toBeVisible();
  });

  it("says whether it gets better, from the first month to the last", async () => {
    open();
    const trend = await card("Is client health getting better or worse?");
    expect(trend.getByText("Worse: at risk went from 0 in July to 2 in December.")).toBeVisible();
    await userEvent.click(trend.getByRole("radio", { name: "Table" }));
    expect(row(trend, "Dec")).toEqual(["Dec", "5", "2", "2", "2"]);
  });

  it("starts the comparison at the first month that has a score", async () => {
    const [july, ...rest] = HEALTH_REPORT.by_month;
    open({ ...HEALTH_REPORT, by_month: [{ ...july!, healthy: 0, watch: 0, at_risk: 0 }, ...rest] });
    expect((await card("Is client health getting better or worse?")).getByText("Worse: at risk went from 0 in August to 2 in December.")).toBeVisible();
  });

  it("does not speak for a feature that no client answered about", async () => {
    const used = { clients: 9, of: 9 };
    open({ ...HEALTH_REPORT, features: { ...HEALTH_REPORT.features, used_by: { courses: used, exams: used, video_questions: { clients: 0, of: 0 }, payments: used, khatwa_ai: used } } });
    expect((await card("Which features do clients really use?")).getByText("Every feature we have an answer for is used by more than a third of the clients.")).toBeVisible();
  });

  it("says that the client is archived, and leads back to all of them", async () => {
    const { router } = open({ ...HEALTH_REPORT, client: { id: "x", name: "Old Client", counted: false, counted_from: null }, clients: 0, measured: 0, rows: [] }, MAY, "/reports/client-health?client=x");
    expect(await screen.findByText("Old Client is archived")).toBeVisible();
    expect(screen.queryByRole("note")).toBeNull(); // said once
    await userEvent.click(screen.getByRole("button", { name: "All clients" }));
    expect(router.state.location.search).toBe("");
  });

  it.each([
    ["en", "This client is not counted in the company's numbers: it is still a trial, it is our own, or it is archived.", "Its students and use are counted from", "5 Oct 2026."],
    ["ar", "العميل ده مش محسوب في أرقام الشركة: لسه في التجربة، أو بتاعنا، أو متأرشف.", "طلابه واستخدامه محسوبين من", "5 أكتوبر 2026."],
  ] as const)("says whether the one client is counted, and since when (%s)", async (language, note, since, day) => {
    const show = (client: HealthReport["client"]) => renderApp("/reports/client-health?client=c1", { ...meWith(...MAY), language }, (_request, url) => Response.json(url.pathname === "/api/reports/client-health/"
      ? { ...HEALTH_REPORT, client, clients: 1, measured: 1, rows: HEALTH_REPORT.rows.slice(0, 1) } : { results: [], count: 0, next: null, previous: null }));
    const plain = () => document.body.textContent!.replace(/[\u2066-\u2069]/g, "");
    const one = { id: "c1", name: "Sample Client 01" };
    show({ ...one, counted: false, counted_from: null });
    expect((await screen.findByRole("note")).textContent).toBe(note); // and nothing about money: none is on this page
    expect(plain()).not.toContain(since);
    cleanup();
    show({ ...one, counted: true, counted_from: "2026-10-05" });
    await waitFor(() => expect(plain()).toContain(`${since} ${day}`));
    expect(screen.queryByRole("note")).toBeNull();
    cleanup();
    show(one);
    await screen.findByRole("table"); // not a region: the toasts' one is there before the numbers are
    expect(plain()).not.toContain(since);
    expect(screen.queryByRole("note")).toBeNull();
  });

  it("says that no client is live yet, not that there is no client", async () => {
    open({ ...HEALTH_REPORT, clients: 0, measured: 0, rows: [] });
    expect(await screen.findByText("No live client yet")).toBeVisible();
    expect(screen.getByText("The first client that goes live shows here, with a score after its first report.")).toBeVisible();
  });

  it("shows what is used, and names what the platform does not report", async () => {
    open();
    const features = await card("Which features do clients really use?");
    expect(features.getByText("Used by a third of the clients or fewer: Video questions (3 of 9), Khatwa AI (3 of 9).")).toBeVisible();
    expect(features.getByText("The platform does not report these yet: codes, community, parents, certificates.")).toBeVisible();
    expect(features.getByRole("img", { name: "Sample Academy 15, Exams: does not use it" })).toBeInTheDocument();
  });

  it.each([[["finance.view"]], [["clients.business_metrics"]]])("is refused without both permissions: %j", async (permissions) => {
    const { fetch } = open(HEALTH_REPORT, permissions);
    expect(await screen.findByText("You don't have access to this page")).toBeVisible();
    expect(requestsOf(fetch).some((line) => line.includes("/api/reports/"))).toBe(false);
  });
});
