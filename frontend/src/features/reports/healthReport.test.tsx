import { screen, within } from "@testing-library/react";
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
    const { router } = open({ ...HEALTH_REPORT, client: { id: "x", name: "Old Client" }, clients: 0, measured: 0, rows: [] }, MAY, "/reports/client-health?client=x");
    expect(await screen.findByText("Old Client is archived")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "All clients" }));
    expect(router.state.location.search).toBe("");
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
