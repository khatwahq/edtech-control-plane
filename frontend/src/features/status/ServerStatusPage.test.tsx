import { act, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { meWith } from "@/test/api";
import { history, NOW, routesPage, serverStatus, valueRow } from "@/test/fixtures/status";
import { renderApp } from "@/test/renderApp";

import type { ServerStatus } from "./statusApi";

const PATH = "/fleet/servers/s1/status";
const HISTORY_KEYS = ["cpu_pct", "mem_pct", "disk_pct_max", "load1", "app_rpm", "app_p95_ms", "app_5xx", "db_conn_used"];

function serve(status: ServerStatus = serverStatus()) {
  return (_request: Request, url: URL) => {
    if (url.pathname === "/api/servers/s1/status/") return Response.json(status);
    if (url.pathname === "/api/servers/s1/status/history/") {
      const range = url.searchParams.get("range") as "24h" | "7d" | "30d";
      return Response.json(history(range, url.searchParams.get("group") as "app", HISTORY_KEYS));
    }
    if (url.pathname === "/api/servers/s1/status/routes/") return Response.json(routesPage(url.searchParams));
    if (url.pathname === "/api/servers/s1/limits/") return Response.json({ results: [], states: {}, drift: {} });
    return undefined;
  };
}

const calls = (fetch: { mock: { calls: unknown[][] } }, path: string) =>
  fetch.mock.calls.map(([request]) => new URL((request as Request).url)).filter((url) => url.pathname === path);

async function openTab(user: ReturnType<typeof userEvent.setup>, name: string | RegExp) {
  await user.click(await screen.findByRole("tab", { name }));
  return within(await screen.findByRole("tabpanel"));
}

describe("Server status page", () => {
  it("shows the reachability, the worst open alert, last check and stage in the header, and the eleven tabs with a dot where something is wrong", async () => {
    renderApp(PATH, meWith("servers.view"), serve());
    const heading = await screen.findByRole("heading", { level: 1 });
    expect(heading).toHaveTextContent(/^System status$/);
    const header = within(heading.closest("header")!);
    await header.findByText("Up");
    const facts = Object.fromEntries(header.getAllByRole("term").map((term) => [term.textContent, term.nextElementSibling?.textContent]));
    expect(facts).toEqual({ Reachability: "Up", "Worst open alert": "Warning" });
    expect(screen.getByText(/stage:/)).toHaveTextContent("web-1 · Client A · last check 2 min ago · stage: production");
    const tabs = screen.getAllByRole("tab").map((tab) => tab.textContent);
    expect(tabs).toEqual([
      "Overview", "Infrastructure (warning)", "Database", "App performance (critical)", "Errors", "Security", "Backups",
      "Deploy", "Jobs and services", "Runtime", "Alert limits",
    ]);
  });

  it.each([["en", "Servers", "Server details"], ["ar", "السيرفرات", "تفاصيل السيرفر"]] as const)("leads back to the servers and to the server's own panel (%s)", async (language, servers, details) => {
    renderApp(PATH, { ...meWith("servers.view"), language }, serve());
    const main = within((await screen.findByRole("heading", { level: 1 })).closest("section")!);
    expect(await main.findByRole("link", { name: details })).toHaveAttribute("href", "/servers?server=s1");
    expect(main.getByRole("link", { name: servers })).toHaveAttribute("href", "/servers");
  });

  it("shows each value with its detail, its source line with the effective limits, and its badge", async () => {
    const user = userEvent.setup();
    renderApp(PATH, meWith("servers.view"), serve());
    const panel = await openTab(user, /Infrastructure/);
    const cpu = within(panel.getByRole("listitem", { name: "CPU" }));
    expect(cpu.getByText("4 cores")).toBeInTheDocument();
    expect(cpu.getByText(/^Source: server agent/)).toHaveTextContent("Source: server agent · last check 2 min ago · data fresh · limits: warning 80, critical 95");
    expect(cpu.getByText("healthy")).toBeInTheDocument();
    expect(within(panel.getByRole("listitem", { name: "Disk" })).getByText("warning")).toBeInTheDocument();
    const load = within(panel.getByRole("listitem", { name: "Load" }));
    expect(load.getByText("stale")).toBeInTheDocument();
    expect(load.getByText(/data stale/)).toBeInTheDocument();
    const security = await openTab(user, "Security");
    expect(security.getByText("muted")).toBeInTheDocument();
  });

  it("names the external probe and the panel's records as sources", async () => {
    const user = userEvent.setup();
    renderApp(PATH, meWith("servers.view"), serve());
    expect(await screen.findByText(/^Source: external probe/)).toHaveTextContent(/^Source: external probe · last check 2 min ago · data fresh$/);
    const deploy = await openTab(user, "Deploy");
    expect(deploy.getByText("Source: panel records")).toBeInTheDocument();
  });

  it("switches the charts between 24 hours, 7 days and 30 days", async () => {
    const user = userEvent.setup();
    const { fetch } = renderApp(PATH, meWith("servers.view"), serve());
    const panel = await openTab(user, /Infrastructure/);
    await waitFor(() => expect(panel.getByText(/^CPU:/)).toHaveTextContent("CPU: 20%"));
    await user.click(panel.getByRole("radio", { name: "7 days" }));
    await waitFor(() => expect(panel.getByText(/^CPU:/)).toHaveTextContent("CPU: 70%"));
    expect(panel.getByRole("radio", { name: "7 days" })).toHaveAttribute("aria-checked", "true");
    await user.click(panel.getByRole("radio", { name: "30 days" }));
    await waitFor(() => expect(calls(fetch, "/api/servers/s1/status/history/").map((url) => url.searchParams.get("range")))
      .toEqual(expect.arrayContaining(["24h", "7d", "30d"])));
    expect(calls(fetch, "/api/servers/s1/status/history/").every((url) => url.searchParams.get("group") === "infrastructure")).toBe(true);
  });

  it("sorts the slowest routes on the server, pages them 10 at a time, and switches the period", async () => {
    const user = userEvent.setup();
    const { fetch } = renderApp(PATH, meWith("servers.view"), serve());
    const panel = await openTab(user, /App performance/);
    const table = await panel.findByRole("table", { name: "Slowest routes" });
    await waitFor(() => expect(within(table).getAllByRole("row")).toHaveLength(11));
    expect(panel.getByText("1–10 of 24 routes")).toBeInTheDocument();
    expect(within(table).getByRole("columnheader", { name: /p95/ })).toHaveAttribute("aria-sort", "descending");

    await user.click(panel.getByRole("button", { name: "Next" }));
    expect(await panel.findByText("11–20 of 24 routes")).toBeInTheDocument();
    await waitFor(() => expect(panel.getByRole("button", { name: "Next" })).toBeEnabled());
    await user.click(panel.getByRole("button", { name: "Next" }));
    expect(await panel.findByText("21–24 of 24 routes")).toBeInTheDocument();

    await user.click(panel.getByRole("button", { name: "Sort by Requests" }));
    await waitFor(() => expect(within(table).getByRole("columnheader", { name: /Requests/ })).toHaveAttribute("aria-sort", "descending"));
    await user.click(panel.getByRole("button", { name: "Sort by Requests" }));
    await user.click(panel.getByRole("radio", { name: "Last day" }));
    await waitFor(() => {
      const last = calls(fetch, "/api/servers/s1/status/routes/").at(-1)!;
      expect(Object.fromEntries(last.searchParams)).toEqual({ window: "day", sort: "requests", order: "asc", page: "1" });
    });
    expect(calls(fetch, "/api/servers/s1/status/routes/").some((url) => url.searchParams.get("page") === "3")).toBe(true);
  });

  it("refreshes on the chosen interval, and not at all when auto-refresh is off", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true, now: Date.parse(NOW) });
    try {
      const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });
      const { fetch } = renderApp(PATH, meWith("servers.view"), serve());
      await screen.findByRole("tab", { name: "Overview" });
      const asked = () => calls(fetch, "/api/servers/s1/status/").length;
      await user.click(screen.getByRole("combobox", { name: "Auto-refresh" }));
      await user.click(await screen.findByRole("option", { name: "30 s" }));
      const before = asked();
      await act(async () => { await vi.advanceTimersByTimeAsync(31_000); });
      await waitFor(() => expect(asked()).toBeGreaterThan(before));

      await user.click(screen.getByRole("combobox", { name: "Auto-refresh" }));
      await user.click(await screen.findByRole("option", { name: "Off" }));
      const off = asked();
      await act(async () => { await vi.advanceTimersByTimeAsync(400_000); });
      expect(asked()).toBe(off);

      await user.click(screen.getByRole("button", { name: "Refresh" }));
      await waitFor(() => expect(asked()).toBe(off + 1));
    } finally {
      vi.useRealTimers();
    }
  });

  it("shows the empty states: no server errors, nothing in maintenance", async () => {
    const user = userEvent.setup();
    renderApp(PATH, meWith("servers.view"), serve());
    expect((await openTab(user, "Errors")).getByText("No server errors in this period")).toBeInTheDocument();
    expect((await openTab(user, "Runtime")).getByText("No maintenance window recorded.")).toBeInTheDocument();
  });

  it("lists the latest server errors when there are some", async () => {
    const user = userEvent.setup();
    renderApp(PATH, meWith("servers.view"), serve(serverStatus({
      errors: [{ route: "/api/things/{id}/", status: 500, exception: "ValueError", count: 3 }],
    })));
    const table = within(await (await openTab(user, "Errors")).findByRole("table", { name: "Latest server errors" }));
    expect(table.getByText("/api/things/{id}/")).toBeInTheDocument();
    expect(table.getByText("ValueError")).toBeInTheDocument();
  });

  it("shows the inventory with its drift marks, uptime, outages and open alerts, and the cost only to servers.costs", async () => {
    renderApp(PATH, meWith("servers.view"), serve());
    const inventory = within(await screen.findByRole("region", { name: "Inventory" }));
    expect(inventory.getByText("reported 6")).toBeInTheDocument();
    expect(inventory.queryByText("Cost")).toBeNull();
    expect(within(screen.getByRole("region", { name: "Uptime" })).getByText("99.95 %")).toBeInTheDocument();
    expect(within(screen.getByRole("list", { name: "Open alerts" })).getByText("Disk at 84 %")).toBeInTheDocument();
    expect(within(screen.getByRole("table", { name: "Outages" })).getByText("10 min")).toBeInTheDocument();
  });

  it("shows the cost to a holder of servers.costs", async () => {
    const status = serverStatus();
    status.server.cost = { amount: "540.00", currency: "USD", period: "year", monthly: "45.00" };
    renderApp(PATH, meWith("servers.view", "servers.costs"), serve(status));
    const inventory = within(await screen.findByRole("region", { name: "Inventory" }));
    expect(inventory.getByText("USD 540.00 billed yearly (USD 45.00 a month)")).toBeInTheDocument();
  });

  it("shows a monthly cost with its currency and no conversion", async () => {
    const status = serverStatus();
    status.server.cost = { amount: "1234.5", currency: "EUR", period: "month", monthly: "1234.50" };
    renderApp(PATH, meWith("servers.view", "servers.costs"), serve(status));
    const inventory = within(await screen.findByRole("region", { name: "Inventory" }));
    expect(inventory.getByText("EUR 1,234.50 a month")).toBeInTheDocument();
  });

  it("shows a critical alert of a server that answers as Up with a Critical worst alert", async () => {
    renderApp(PATH, meWith("servers.view"), serve(serverStatus({
      alerts: [{ kind: "backup.failed", severity: "critical", text: "Backup failed", opened_at: NOW, last_seen_at: NOW, acknowledged: false }],
    })));
    const header = within((await screen.findByRole("heading", { level: 1 })).closest("header")!);
    await waitFor(() => expect(header.getByText("Critical").closest("[data-severity]")).toHaveAttribute("data-severity", "critical"));
    expect(header.getByText("Up")).toBeInTheDocument();
  });

  it("dims the agent's values of a server that is down, with their age, but not the probe's own result", async () => {
    const user = userEvent.setup();
    renderApp(PATH, meWith("servers.view"), serve(serverStatus({ state: "down" })));
    const overview = within(await screen.findByRole("list", { name: "Health checks" }));
    expect(overview.getByRole("listitem", { name: "Site responds" }).querySelector("[data-stale]")).toBeNull();
    const panel = await openTab(user, /Infrastructure/);
    const cpu = panel.getByRole("listitem", { name: "CPU" });
    const stale = cpu.querySelector("[data-stale]");
    expect(stale).toHaveTextContent("42 %as of 2 min ago");
    expect(stale!.firstElementChild).toHaveClass("text-t3");
    expect(stale!.firstElementChild).not.toHaveClass("text-gray-900");
    // the tables under them come from the same old report: each says when, and no container reads as running fine
    for (const [section, table] of [["Containers", "Containers"], ["Disks", "Disks"], ["Network interfaces", "Network interfaces"]] as const) {
      const card = panel.getByRole("region", { name: section });
      expect(card).toHaveTextContent(/as of 2 min ago/);
      for (const row of within(within(card).getByRole("table", { name: table })).getAllByRole("row").slice(1)) expect(row).toHaveAttribute("data-stale", "true");
    }
    expect(within(panel.getByRole("table", { name: "Containers" })).getByText("running").closest("span[class*=bg-]")?.className ?? "").not.toMatch(/ok-/);
    const errors = await openTab(user, "Errors");
    expect(errors.getByRole("region", { name: "Latest server errors" })).toHaveTextContent(/as of 2 min ago/);
  });

  it("dims a value whose source is stale even while the server is up, and leaves fresh values as they are", async () => {
    const user = userEvent.setup();
    renderApp(PATH, meWith("servers.view"), serve());
    const panel = await openTab(user, /Infrastructure/);
    expect(panel.getByRole("listitem", { name: "Load" }).querySelector("[data-stale]")).toHaveTextContent("1.2as of 9 min ago");
    expect(panel.getByRole("listitem", { name: "CPU" }).querySelector("[data-stale]")).toBeNull();
    const deploy = await openTab(user, "Deploy");
    expect(deploy.getByRole("listitem", { name: "Installed version" }).querySelector("[data-stale]")).toBeNull();
  });

  it("dims the request tiles of a silent server", async () => {
    const user = userEvent.setup();
    renderApp(PATH, meWith("servers.view"), serve(serverStatus({ state: "silent" })));
    const panel = await openTab(user, /App performance/);
    const tiles = within(panel.getByRole("region", { name: "Requests now" }));
    expect(tiles.getByText("1450 ms").closest("[data-stale]")).toHaveTextContent("as of 2 min ago");
  });

  it("shows every time relative with the exact Cairo time on focus, and the renewal day relative with the exact day", async () => {
    const user = userEvent.setup();
    renderApp(PATH, meWith("servers.view"), serve());
    const alerts = within(await screen.findByRole("list", { name: "Open alerts" }));
    const opened = alerts.getByText("30 min ago");
    expect(opened.tagName).toBe("TIME");
    opened.focus();
    expect(await screen.findByRole("tooltip")).toHaveTextContent("7 Dec 2026, 11:30 Cairo time");
    await user.keyboard("{Escape}");
    const outages = within(screen.getByRole("table", { name: "Outages" }));
    expect(outages.getByText("2 days ago", { selector: "time[datetime='2026-12-05T08:00:00.000Z']" })).toBeInTheDocument();
    const renewal = within(screen.getByRole("region", { name: "Inventory" })).getByText("in 25 days");
    renewal.focus();
    expect(await screen.findByRole("tooltip")).toHaveTextContent("1 Jan 2027");
    expect(document.body.textContent).not.toMatch(/\d{1,2}\/\d{1,2}\/\d{4}/);
  });

  it("labels the chart's time range in Cairo time, with unambiguous dates", async () => {
    const user = userEvent.setup();
    renderApp(PATH, meWith("servers.view"), serve());
    const panel = await openTab(user, /Infrastructure/);
    expect((await panel.findAllByText("From 7 Dec 2026, 11:58 to 7 Dec 2026, 11:59, Cairo time."))[0]).toBeInTheDocument();
  });

  it("has one title, and sends a reader of deployments to their page", async () => {
    const user = userEvent.setup();
    renderApp(PATH, meWith("servers.view", "deploy.uat"), serve());
    expect(await screen.findByRole("heading", { name: "System status", level: 1 })).toHaveClass("text-[28px]");
    expect((await openTab(user, "Deploy")).getByRole("link", { name: "Open deployments" })).toHaveAttribute("href", "/deployments");
  });

  it("has no link to the deployments for someone who cannot read them", async () => {
    const user = userEvent.setup();
    renderApp(PATH, meWith("servers.view"), serve());
    expect((await openTab(user, "Deploy")).queryByRole("link", { name: "Open deployments" })).toBeNull();
  });

  it("has no English sentence left in Arabic on any tab, the server's own words included", async () => {
    const user = userEvent.setup();
    const row = (key: string, name: string, value: string, detail: string, source: "agent" | "probe" | "panel" = "agent") => valueRow({ key, name, value, detail, source });
    const tabs = {
      overview: [row("tls", "TLS certificate", "89 days left", "expires 6 Mar 2027 · covers the four names", "probe"), row("agent", "Agent report", "2 min ago", "the agent reports every 60 s"), row("renewal", "Provider renewal", "in 25 days", "1 Jan 2027 · Provider X", "panel")],
      infrastructure: [row("memory", "Memory usage", "61 %", "3 GB free of 8 GB · swap 0 B of 2 GB")],
      database: [row("db_connections", "Connections used of the maximum", "12 %", "12 of 100 · active 3 · idle 8 · idle in transaction 1")],
      app: [row("app_rpm", "Requests per minute (last hour)", "42 req/min", "2,520 requests in the last hour")],
      errors: [row("app_timeouts", "Timeouts and cancelled requests (last hour)", "3", "timed out 1 · cancelled by the user 2")],
      security: [row("ufw", "Firewall (ufw)", "active", "")],
      backups: [row("backup_nightly", "Nightly backup", "5 h ago", "3.8 GB · 412 dump entries")],
      deploy: [row("installed", "Installed version (panel record)", "v1.9.0", "recorded 1 Dec 2026, 12:00 Cairo time", "panel")],
      jobs: [row("beat", "Scheduler last run", "1 min ago", "")],
      runtime: [row("maintenance", "Maintenance", "not in maintenance", "", "panel")],
    };
    const base = serverStatus();
    const status = serverStatus({
      tabs, server: { ...base.server, stage: "live", cost: { amount: "540.00", currency: "USD", period: "year", monthly: "45.00" } },
      backups: [{ kind: "nightly", stamp: NOW, ok: true, size: 2 ** 30, dump_entries: 412 }],
      errors: [{ route: "/api/things/{id}/", status: 500, exception: "ValueError", count: 3 }],
      maintenance: [{ started_at: NOW, planned_end: NOW, ended_at: null, reason: "x", ended_by_system: false }],
    });
    renderApp(PATH, { ...meWith("servers.view", "servers.costs", "deploy.uat", "monitoring.limits"), language: "ar" }, (request, url) =>
      url.pathname === "/api/servers/s1/limits/"
        ? Response.json({ drift: { vcpu: { entered: 4, reported: 8 } }, states: { cpu: { level: "warning", value: 88, muted: true } }, results: [{
          key: "cpu", label: "CPU", unit: "%", lower_is_worse: false, editable: true, default: { warning: 80, critical: 95, sustained: 300 }, fleet: null, override: null,
          effective: { warning: 80, critical: 95, sustained: 300 }, override_version: null, bounds: { warning: [50, 95], critical: [70, 100], sustained: [60, 3600] },
        }] })
        : serve(status)(request, url));
    const names = (await screen.findAllByRole("tab")).map((tab) => tab.textContent!);
    expect(names).toHaveLength(11);
    for (const [index, name] of names.entries()) {
      expect(name).not.toMatch(/[A-Za-z]/);
      await user.click(screen.getAllByRole("tab")[index]!);
      const panel = await screen.findByRole("tabpanel");
      await waitFor(() => expect(within(panel).queryAllByRole("status")).toHaveLength(0));
      const text = panel.textContent!.replaceAll(/Client A|Provider X|Debian 13/g, "");
      expect(text.match(/[A-Za-z']{3,} [A-Za-z']{2,}/g), name).toBeNull();
      for (const cell of panel.querySelectorAll("thead th")) expect(cell).toHaveClass("text-start");
    }
  });

  it("says the stage and the cost in Arabic", async () => {
    const base = serverStatus();
    const status = serverStatus({ server: { ...base.server, stage: "uat", cost: { amount: "540.00", currency: "USD", period: "year", monthly: "45.00" } } });
    renderApp(PATH, { ...meWith("servers.view", "servers.costs"), language: "ar" }, serve(status));
    expect(await screen.findByText("تجربة")).toBeVisible();
    const text = screen.getByRole("main").textContent!.replaceAll(/[\u2066-\u2069]/g, "");
    expect(text).toContain("540.00 دولار بتتدفع كل سنة (45.00 دولار في الشهر)");
    expect(text).not.toMatch(/UAT|USD/);
  });

  it("shows the containers, disks, network and the deploy facts", async () => {
    const user = userEvent.setup();
    renderApp(PATH, meWith("servers.view"), serve());
    const infra = await openTab(user, /Infrastructure/);
    expect(within(infra.getByRole("table", { name: "Containers" })).getByText("backend")).toBeInTheDocument();
    expect(within(infra.getByRole("table", { name: "Disks" })).getByText("60 GB (75 %)")).toBeInTheDocument();
    expect(within(infra.getByRole("table", { name: "Network interfaces" })).getByText("active interfaces")).toBeInTheDocument();
    const deploy = await openTab(user, "Deploy");
    expect(within(deploy.getByRole("table", { name: "Image digests" })).getByText("sha256:abcdef")).toBeInTheDocument();
    expect(deploy.getByText("Version 3 · 176 days left")).toBeInTheDocument();
  });

  it("on a phone every table's row is a card: each value carries its column's name, and the routes keep their sort buttons", async () => {
    const user = userEvent.setup();
    renderApp(PATH, meWith("servers.view"), serve());
    let seen = 0;
    for (const tab of [/^Infrastructure/, /^App/, /^Backups/]) {
      await openTab(user, tab);
      for (const table of await screen.findAllByRole("table")) {
        const heads = within(table).getAllByRole("columnheader").map((head) => head.textContent);
        const cells = [...table.querySelectorAll("tbody tr")].map((row) => [...row.querySelectorAll("td")].map((cell) => cell.getAttribute("data-label")));
        for (const labels of cells) expect(labels).toEqual(heads);
        seen += cells.length;
        expect(table).toHaveClass("max-[760px]:[&_tbody_tr]:grid");
        const sorts = within(table).queryAllByRole("button", { name: /^Sort by/ }).length > 0;
        expect(table.classList.contains("max-[760px]:[&_thead]:not-sr-only")).toBe(sorts);
        expect(table.classList.contains("max-[760px]:[&_thead]:sr-only")).toBe(!sorts);
      }
    }
    expect(seen).toBeGreaterThan(5);
  });

  it("is closed to a user without a server permission", async () => {
    renderApp(PATH, meWith("alerts.view"), serve());
    expect(await screen.findByText("You don't have access to this page")).toBeInTheDocument();
  });

  it("offers no export, download or copy anywhere on the page", async () => {
    renderApp(PATH, meWith("servers.view", "servers.costs", "monitoring.limits"), serve(serverStatus({
      tabs: { ...serverStatus().tabs, overview: [valueRow({ key: "probe_http", name: "Site responds", source: "probe" })] },
    })));
    await screen.findByRole("tab", { name: "Overview" });
    for (const name of [/export/i, /download/i, /copy/i, /csv/i, /print/i]) {
      expect(screen.queryByRole("button", { name })).toBeNull();
      expect(screen.queryByRole("link", { name })).toBeNull();
    }
  });
});
