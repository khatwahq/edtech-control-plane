import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { meWith, requestsOf } from "@/test/api";
import { renderApp } from "@/test/renderApp";
import { OPERATIONS_REPORT } from "@/test/reports";

import type { OperationsReport } from "./reportsApi";

const open = (changes: Partial<OperationsReport> = {}, permissions = ["servers.view"], path = "/reports/operations") => renderApp(path, meWith(...permissions), (_request, url) =>
  Response.json(url.pathname === "/api/reports/operations/" ? { ...OPERATIONS_REPORT, ...changes } : { results: [], count: 0, next: null, previous: null }));
const card = async (name: string) => within(await screen.findByRole("region", { name }));
const kpi = (name: string) => screen.findByRole("group", { name });
const row = (region: ReturnType<typeof within>, name: string) => [...region.getByRole("rowheader", { name }).closest("[role=row]")!.children].map((cell) => cell.textContent);
const table = async (region: ReturnType<typeof within>) => userEvent.click(region.getByRole("radio", { name: "Table" }));

describe("Reports, Operations", () => {
  it.each([
    [0, "ولا واحد من 12 سيرفر عليه مراقبة.", null, null, "ولا واحد اتقفل، ولسه مفتوح واحد", "آخر 6 شهور", "0 يوم عليه مراقبة"],
    [1, "واحد من 12 سيرفر عليه مراقبة.", "سيرفر واحد مش متقاس.", "نوع واحد كمان في الجدول.", "واحد اتقفل، ولسه مفتوح واحد", null, "يوم واحد عليه مراقبة"],
    [2, "اتنين من 12 سيرفر عليهم مراقبة.", "سيرفرين مش متقاسين.", "نوعين كمان في الجدول.", "اتنين اتقفلوا، ولسه مفتوح اتنين", "آخر شهرين", "يومين عليهم مراقبة"],
    [3, "3 من 12 سيرفر عليهم مراقبة.", "3 سيرفرات مش متقاسة.", "3 أنواع كمان في الجدول.", "3 اتقفلوا، ولسه مفتوح 3", "آخر 3 شهور", "3 أيام عليها مراقبة"],
    [11, "11 من 12 سيرفر عليهم مراقبة.", "11 سيرفر مش متقاس.", "11 نوع كمان في الجدول.", "11 اتقفلوا، ولسه مفتوح 11", "آخر 11 شهر", "11 يوم عليه مراقبة"],
  ])("counts in Arabic: %i", async (n, checked, unmeasured, kinds, closed, months, days) => {
    const { alerts, deployments, disks, uptime } = OPERATIONS_REPORT;
    if (alerts.hidden || deployments.hidden) throw new Error("the sample shows both");
    const times = <T,>(count: number, make: (index: number) => T) => Array.from({ length: count }, (_, index) => make(index));
    const body: OperationsReport = { ...OPERATIONS_REPORT, servers: 12, measured: n,
      disks: [disks[0]!, ...times(n, (index) => ({ ...disks.at(-1)!, server: { id: `s${index}`, label: `srv-${index}` } }))],
      uptime: { ...uptime, rows: [{ ...uptime.rows[0]!, days: times(12, (index) => (index < n ? 10_000 : null)) }] },
      deployments: { ...deployments, by_month: times(n || 6, (index) => ({ month: `2026-${String(index + 1).padStart(2, "0")}-01`, worked: 1, failed: 0 })) },
      alerts: { ...alerts, count: n === 0 ? 1 : 2 * n, open: n || 1, by_kind: times(6 + n, (index) => ({ kind: `kind.${index}`, count: 1, open: index === 0 ? 1 : 0 })) } };
    renderApp("/reports/operations", { ...meWith("servers.view", "deployments.view", "alerts.view"), language: "ar" }, (_request, url) =>
      Response.json(url.pathname === "/api/reports/operations/" ? body : { results: [], count: 0, next: null, previous: null }));
    const bare = (text: string | null) => (text ?? "").replace(/[\u2066-\u2069]/g, "");
    await waitFor(() => expect(bare(document.body.textContent)).toContain(checked));
    for (const text of [unmeasured, kinds, closed, months]) if (text) expect(bare(document.body.textContent)).toContain(text);
    expect(screen.getAllByRole("img").map((one) => bare(one.getAttribute("aria-label"))).filter((label) => label.startsWith(`${days}.`))).toHaveLength(1);
  });

  it("shows the uptime, the deployments, the alerts and the newest version", async () => {
    open();
    expect(await kpi("Servers up")).toHaveTextContent("99.92%Down for 35 minutes in this period");
    expect(await kpi("Deployments that worked")).toHaveTextContent("96%22 of 23");
    expect(await kpi("Alerts")).toHaveTextContent(/^Alerts10.*23%vs November/);
    expect(await kpi("On the newest version")).toHaveTextContent("5/8v1.4.0");
    expect(screen.getByText("7 of 8 servers are checked.")).toBeVisible();
  });

  it("shows each server's days, and never an unchecked one as up", async () => {
    open();
    const servers = await card("Servers: up and down");
    expect(screen.getByRole("region", { name: "Servers: up and down" })).toHaveTextContent("srv-staging is not checked, so it does not count.");
    expect(row(servers, "srv-staging")).toEqual(["srv-staging", "—", "Not measured", "Not measured", "Not measured"]);
    expect(row(servers, "srv-sample-12").slice(3)).toEqual(["26 minutes", "99.93%"]);
    expect(servers.getAllByRole("img", { name: "27 days checked. Not every check was answered on: 12 Dec 97.20%" })).toHaveLength(3);
    expect(servers.getByRole("link", { name: "srv-bluebird" })).toHaveAttribute("href", "/fleet/servers/srv-bluebird/status");
  });

  it("leaves the days out of a period that is too long for them", async () => {
    open({ uptime: { ...OPERATIONS_REPORT.uptime, rows: OPERATIONS_REPORT.uptime.rows.map((one) => ({ ...one, days: [] })) } });
    const servers = await card("Servers: up and down");
    expect(servers.getAllByRole("columnheader").map((head) => head.textContent)).toEqual(["Server", "Client", "Down for", "Up"]);
    expect(servers.getByText("The days show for a period of up to 92 days.")).toBeVisible();
  });

  it("leaves out the deployments and the alerts of a person who may not read them", async () => {
    open({ deployments: { hidden: true }, alerts: { hidden: true } });
    await kpi("Servers up");
    expect(screen.queryByRole("group", { name: "Deployments that worked" })).toBeNull();
    expect(screen.queryByRole("group", { name: "Alerts" })).toBeNull();
    expect(screen.queryByRole("region", { name: "Deployments" })).toBeNull();
    expect(screen.queryByRole("region", { name: "Alerts by kind" })).toBeNull();
  });

  it("names the kinds of alerts and what is still open", async () => {
    open();
    const alerts = await card("Alerts by kind");
    expect(alerts.getByText("9 closed, 1 still open (Nightly backup is late).")).toBeVisible();
    await table(alerts);
    expect(row(alerts, "Server is down")).toEqual(["Server is down", "3", "0"]);
  });

  it("says who is held at a version, and which version nobody knows", async () => {
    open({ versions: { ...OPERATIONS_REPORT.versions, unknown: 2 } });
    const versions = await card("Which version are the clients on?");
    expect(versions.getByText("Sample Client 09 is held at v1.3.0, so it gets no updates.")).toBeVisible();
    await table(versions);
    expect(row(versions, "v1.4.0")).toEqual(["v1.4.0", "20 Dec 2026", "5"]);
    expect(row(versions, "Not known")).toEqual(["Not known", "—", "2"]);
  });

  it("says that there are more versions than it draws", async () => {
    const rows = Array.from({ length: 8 }, (_, i) => ({ tag: `v1.${8 - i}.0`, published_at: null, servers: 1 }));
    open({ versions: { ...OPERATIONS_REPORT.versions, newest: "v1.8.0", rows, pinned: [] } });
    expect((await card("Which version are the clients on?")).getByText("The 6 newest versions are drawn. The table has them all.")).toBeVisible();
  });

  it("says it plainly for one server, and names no month for one day", async () => {
    const day = { ...OPERATIONS_REPORT.period, from: "2026-12-27", to: "2026-12-27" };
    open({ servers: 1, measured: 1, period: day, uptime: { ...OPERATIONS_REPORT.uptime, rows: [{ ...OPERATIONS_REPORT.uptime.rows[0]!, days: [10_000] }] } });
    expect(await screen.findByText("The server is checked.")).toBeVisible();
    expect(screen.getByRole("columnheader", { name: "Every day of the period" })).toBeVisible();
  });

  it("names the server past the limit and the next one to reach it", async () => {
    open();
    const disks = await card("Which server runs out of space first?");
    expect(await screen.findByRole("region", { name: "Which server runs out of space first?" })).toHaveTextContent("srv-sample-12 is at 86%, past the limit of 80%. srv-bluebird passes 80% in about 21 days.");
    expect(disks.getByText("1 server not measured.")).toBeVisible();
    await table(disks);
    expect(row(disks, "srv-sample-15")).toEqual(["srv-sample-15", "22%", "Too few days to say"]);
    expect(row(disks, "srv-staging")).toEqual(["srv-staging", "Not measured", "—"]);
  });

  it("says whether the platforms got faster, and how long a server was away", async () => {
    open();
    expect((await card("Are the platforms fast?")).getByText("They are getting faster: from 420 to 310 milliseconds.")).toBeVisible();
    expect((await card("How long until a server is back?")).getByText("12 minutes on average in December, after 42 minutes in July.")).toBeVisible();
  });

  it("does not call a month without an outage a quick one", async () => {
    const [first, ...rest] = OPERATIONS_REPORT.recovery;
    open({ recovery: [{ ...first!, minutes: null, outages: 0 }, ...rest] });
    const recovery = await card("How long until a server is back?");
    expect(recovery.getByText("A month without a bar had no outage that ended.")).toBeVisible();
    await table(recovery);
    expect(row(recovery, "Jul")).toEqual(["Jul", "0", "—"]);
  });

  it("says when the checks of today begin, just after midnight in Cairo", async () => {
    const rows = OPERATIONS_REPORT.uptime.rows.map((one) => ({ ...one, bp: null, down_minutes: null, days: [null] }));
    open({ measured: 0, uptime: { ...OPERATIONS_REPORT.uptime, bp: null, down_minutes: 0, starts_at: "2026-12-28T02:00:00+02:00", rows } });
    expect(await kpi("Servers up")).toHaveTextContent("The checks begin at 02:00");
    expect((await card("Servers: up and down")).getByText("The checks of today begin at 02:00. Until then there is nothing to show.")).toBeVisible();
    expect(screen.queryByText(/are not checked|No server is checked/)).toBeNull();
  });

  it("sends the client that was chosen", async () => {
    const { fetch } = open({ client: { id: "c1", name: "Sample Client 01" } }, ["servers.view"], "/reports/operations?client=c1");
    await kpi("Servers up");
    expect(requestsOf(fetch).some((line) => line.includes("/api/reports/operations/") && line.includes("client=c1"))).toBe(true);
  });

  it("is empty when no server is in service", async () => {
    open({ servers: 0, measured: 0 });
    expect(await screen.findByText("No server in service yet")).toBeVisible();
  });

  it("is refused without a server permission", async () => {
    const { fetch } = open({}, ["clients.business_metrics"]);
    expect(await screen.findByText("You don't have access to this page")).toBeVisible();
    expect(requestsOf(fetch).some((line) => line.includes("/api/reports/"))).toBe(false);
  });
});
