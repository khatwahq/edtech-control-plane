import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import type { Server } from "@/features/fleet/fleetApi";
import type { Release } from "@/features/releases/releasesApi";
import { apiError, meWith, page, requestsOf } from "@/test/api";
import { renderApp } from "@/test/renderApp";

import type { Deployment } from "./deploymentsApi";

const ALL = ["deploy.uat", "clients.view", "servers.view", "releases.view"];
const release = (tag: string, changes: Partial<Release> = {}): Release => ({ id: tag, tag, commit_sha: "a".repeat(40), published_at: "2026-12-16T09:00:00Z", prerelease: false, html_url: "", withdrawn: false, integrity_alert: false, first_seen_at: "2026-12-16T09:00:00Z", version: 1, ready: true, not_ready_reason: null, ...changes });
const RELEASES = [release("v1.4.0-rc.1", { prerelease: true, ready: false }), release("v1.3.2"), release("v1.3.1"), release("v1.3.0", { withdrawn: true, ready: false, not_ready_reason: "release_not_available" })];
const server = (label: string, tag: string | null, changes: Partial<Server> = {}) => ({ id: label, label, status: "ready", archived_at: null, installed_release: tag, installed_release_tag: tag, ...changes }) as Server;
const SERVERS = [server("server-one", "v1.3.1"), server("server-two", "v1.3.1"), server("server-three", "v1.3.2"), server("server-planned", null, { status: "planned" })];
const row = (id: string, state: string, changes: Partial<Deployment> = {}) => ({ id, state, tag: "v1.3.1", server_label: `server-${id}`, client_name: "Sample Client 01", requested_by: "op@example.test", requested_by_name: "Sample Operator", created_at: "2020-12-09T14:05:00Z", started_at: "2020-12-09T14:10:00Z", ...changes }) as Deployment;

function open({ rows = [row("one", "verified"), row("two", "failed_nothing_changed")], failed = 1, releases = RELEASES, servers = page(SERVERS), count = rows.length, next = null, permissions = ALL, path = "/deployments" }: { rows?: Deployment[]; failed?: number; releases?: Release[]; servers?: unknown; count?: number; next?: string | null; permissions?: string[]; path?: string } = {}) {
  return renderApp(path, meWith(...permissions), (_request, url) => {
    if (url.pathname === "/api/deployments/") return Response.json({ results: rows, count, next, previous: null, summary: { failed_30_days: failed } });
    if (url.pathname === "/api/releases/") return Response.json(page(releases));
    if (url.pathname === "/api/servers/") return Response.json(servers);
    if (url.pathname === "/api/clients/") return Response.json(page([{ id: "c1", name: "Sample Client 01", stage: "uat", status: "active" }, { id: "c2", name: "Sample Client 02", stage: "live", status: "active" }]));
    return undefined;
  });
}
const kpi = (name: string) => screen.findByRole("group", { name });
const cells = (table: HTMLElement, name: string) => [...within(table).getByText(name).closest("[role=row]")!.children].map((cell) => cell.textContent);

describe("Deployments", () => {
  it("counts the servers in service on the newest release that is no trial", async () => {
    open();
    expect(await kpi("Latest release")).toHaveTextContent("v1.3.2Ready · 16 Dec");
    expect(await kpi("Servers on latest")).toHaveTextContent("1 / 32 on v1.3.1");
    expect(await kpi("Last deploy")).toHaveTextContent("9 Dec 2020server-one");
    expect(await kpi("Failed · 30 days")).toHaveTextContent("1Open one to see what happened");
  });

  it("says of each release whether it may be deployed", async () => {
    open();
    const table = await screen.findByRole("table", { name: "Releases" });
    expect(cells(table, "v1.3.2").slice(2, 4)).toEqual(["1", "Latest"]);
    expect(cells(table, "v1.3.1").slice(2, 4)).toEqual(["2", "Ready"]);
    expect(cells(table, "v1.3.0")[3]).toBe("Withdrawn");
    expect(cells(table, "v1.4.0-rc.1")[3]).toBe("Trial release");
  });

  it("gives no count over a part of the servers", async () => {
    open({ servers: { ...page(SERVERS), next: "/api/servers/?page=2" } });
    const table = await screen.findByRole("table", { name: "Releases" });
    expect(cells(table, "v1.3.2")[2]).toBe("—");
    expect(screen.queryByRole("group", { name: "Servers on latest" })).toBeNull();
  });

  it("lists every deployment with its result, and offers no export", async () => {
    open();
    const table = await screen.findByRole("table", { name: "Deployment history" });
    expect(cells(table, "server-one").slice(0, 5)).toEqual(["9 Dec 2020", "v1.3.1", expect.stringContaining("server-one"), "Sample Operator", "Deployed"]);
    expect(cells(table, "server-two")[4]).toBe("Failed, nothing changed");
    expect(within(table).getByRole("link", { name: "server-one" })).toHaveAttribute("href", "/deployments/one");
    expect(screen.queryByRole("button", { name: /export|download|csv|copy|print/i })).toBeNull();
  });

  it("is closed to a person who may deploy but may not read clients, and asks for nothing", async () => {
    const { fetch } = open({ permissions: ["deploy.uat", "releases.view"] });
    expect(await screen.findByText("You don't have access to this page")).toBeVisible();
    expect(screen.queryByRole("link", { name: "Deployments" })).toBeNull();
    expect(requestsOf(fetch).some((line) => line.includes("/api/deployments/"))).toBe(false);
  });

  it("shows the first page when the one in the address is past the end", async () => {
    const { router } = renderApp("/deployments?page=99", meWith("deploy.uat", "clients.view"), (_request, url) =>
      url.pathname !== "/api/deployments/" ? undefined : url.searchParams.get("page") === "99" ? apiError(404, "not_found") : Response.json({ ...page([row("one", "verified")]), summary: { failed_30_days: 0 } }));
    expect(await screen.findByRole("table", { name: "Deployment history" })).toBeVisible();
    expect(router.state.location.search).toBe("");
  });

  it("finds the latest release behind any number of trial ones", async () => {
    const trials = [1, 2, 3, 4, 5].map((n) => release(`v2.0.0-rc.${n}`, { prerelease: true, ready: false }));
    renderApp("/deployments", meWith(...ALL), (_request, url) => {
      if (url.pathname === "/api/deployments/") return Response.json({ ...page([]), summary: { failed_30_days: 0 } });
      if (url.pathname === "/api/releases/") return Response.json(page(url.searchParams.get("prerelease") === "false" ? [release("v1.3.2")] : trials));
      if (url.pathname === "/api/servers/") return Response.json(page(SERVERS));
      return undefined;
    });
    expect(await kpi("Latest release")).toHaveTextContent("v1.3.2");
    expect(await kpi("Servers on latest")).toHaveTextContent("1 / 3");
  });

  it("says how many servers are behind when they are on several releases or have none recorded", async () => {
    open({ servers: page([...SERVERS, server("server-four", "v1.2.0"), server("server-five", null)]) });
    expect(await kpi("Servers on latest")).toHaveTextContent("1 / 53 on other versions · 1 not recorded");
  });

  it("asks for the next page", async () => {
    const { fetch } = open({ count: 30, next: "/api/deployments/?page=2" });
    await userEvent.click(await screen.findByRole("button", { name: "Next" }));
    await waitFor(() => expect(requestsOf(fetch).some((line) => line.includes("/api/deployments/") && line.includes("page=2"))).toBe(true));
  });

  it("shows neither releases nor servers to a person who may not read them, and asks for none", async () => {
    const { fetch } = open({ permissions: ["deploy.uat", "clients.view"] });
    await screen.findByRole("table", { name: "Deployment history" });
    expect(screen.queryByRole("group", { name: "Latest release" })).toBeNull();
    expect(screen.queryByRole("link", { name: "Releases" })).toBeNull();
    expect(screen.queryByRole("button", { name: "New deployment" })).toBeNull();
    expect(requestsOf(fetch).some((line) => /\/api\/(releases|servers)\//.test(line))).toBe(false);
  });

  it("says so when there is no release and nothing was deployed", async () => {
    open({ rows: [], releases: [], failed: 0 });
    expect(await screen.findByRole("heading", { name: "No release is ready yet" })).toBeVisible();
    expect(screen.getByRole("heading", { name: "Nothing deployed yet" })).toBeVisible();
    expect(await kpi("Failed · 30 days")).toHaveTextContent("0Nothing deployed yet");
  });

  it("pauses deploying when the releases could not be read", async () => {
    renderApp("/deployments", meWith(...ALL), (_request, url) => (url.pathname === "/api/releases/" ? apiError(500, "server_error") : url.pathname === "/api/deployments/" ? Response.json({ ...page([]), summary: { failed_30_days: 0 } }) : undefined));
    expect(await screen.findByText("We could not load releases and history")).toBeVisible();
    expect(screen.getByRole("button", { name: "New deployment" })).toBeDisabled();
  });

  it("starts a new deployment with a client this person may deploy to", async () => {
    const user = userEvent.setup();
    open();
    await screen.findByRole("table", { name: "Deployment history" });
    await user.click(screen.getByRole("button", { name: "New deployment" }));
    const dialog = within(await screen.findByRole("dialog", { name: "New deployment" }));
    await user.click(dialog.getByRole("combobox", { name: "Client" }));
    expect(await screen.findByRole("option", { name: "Sample Client 01" })).toBeVisible();
    expect(screen.queryByRole("option", { name: "Sample Client 02" })).toBeNull();
  });
});
