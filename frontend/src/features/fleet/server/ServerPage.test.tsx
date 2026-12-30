import { cleanup, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { apiError, meWith, requestsOf } from "@/test/api";
import { renderApp } from "@/test/renderApp";

import type { ServerPageData } from "./serverPageApi";
import { activityLine, clockOf, lasted, regionText, resultOf, sizeOf } from "./serverWords";

const GB = 2 ** 30;
const NOW = "2026-12-27T18:00:00Z";
const DATA: ServerPageData = {
  server: {
    id: "s1", label: "client-01-prod", status: "ready", state: "ok", archived: false, client_id: "c1", client_name: "Client One", client_stage: "live", client_kind: "customer", domains: ["learn.client-one.example"],
    hostname: null, agent_version: null, provider: "Contabo", provider_ref: "14820931", plan: "Cloud VPS 20", vcpu: 6, ram_mb: 12288, disk_gb: 200, os: "Ubuntu", reported_os: "Ubuntu 24.04 LTS", region: "EU", address: "203.0.113.52",
    added_at: "2026-03-12T10:00:00Z", renewal_date: null, ssh_host_key_fingerprint: "SHA256:8Hq2tXw0aaaaaaaaaaaaaaaaaaaaaaaac4Yk9dLm", installed_release_tag: "v1.3.1", version_since: "2026-03-12T10:00:00Z", uptime_s: 41 * 86400 + 6 * 3600,
  },
  provider_access: false, provider: null,
  resources: {
    reported_at: "2026-12-27T17:58:00Z", fresh: true, uptime_s: 41 * 86400, cpu: { used_pct: 12, cores: 6, load1: 0.42, load5: 0.51, load15: 0.48 }, memory: { used_bytes: 5.8 * GB, total_bytes: 12 * GB },
    disk: { used_pct_max: 71, fullest_used_bytes: 142 * GB, fullest_total_bytes: 200 * GB, forecast: { threshold_pct: 80, status: "growing", days: 21, basis_days: 30 } },
  },
  health: {
    platform: { installed_version: "v1.3.1", reported_version: "v1.3.1", answering: true, response_ms: 180, checked_at: "2026-12-27T17:59:00Z" }, reports: { last_received_at: "2026-12-27T17:58:00Z", fresh: true },
    backup: { last_ok: { kind: "nightly", stamp: "2026-12-27T00:00:00Z", ok: true, size_bytes: 3.8 * GB, dump_entries: null, reported_at: "2026-12-27T00:10:00Z" } },
  },
  security: { reported_at: NOW, fresh: true, firewall_active: true, public_ports: [80, 443], updates_pending: 0, reboot_required: false },
  certificate: { domain: "learn.client-one.example", expires_at: "2027-01-05T18:00:00Z", days_left: 9, checked_at: NOW, error: null, names_missing: [], renewal_timer_enabled: true },
  not_collected: ["hostname", "agent_version"], now: NOW,
};
const serve = (data: ServerPageData = DATA, more: (url: URL) => unknown = () => undefined) => (_request: Request, url: URL) => {
  if (url.pathname === "/api/servers/s1/page/") return Response.json(data);
  const answer = more(url);
  return answer instanceof Response ? answer : answer === undefined ? undefined : Response.json(answer);
};
const VIEWER = meWith("servers.view");
const card = async (name: string) => within((await screen.findByRole("heading", { name })).closest("section")!);

describe("Server page: overview", () => {
  it("needs a server permission", async () => {
    const { fetch } = renderApp("/servers/s1", meWith("clients.view"), serve());
    expect(await screen.findByText("You don't have access to this page")).toBeVisible();
    expect(requestsOf(fetch).filter((line) => line.includes("/servers/s1"))).toEqual([]);
  });

  it("shows who the server is, and says what nobody collects instead of inventing it", async () => {
    renderApp("/servers/s1", VIEWER, serve());
    const identity = await card("Identity");
    for (const text of ["203.0.113.52", "14820931", "Cloud VPS 20", "6 vCPU · 12 GB · 200 GB", "Ubuntu 24.04 LTS", "learn.client-one.example", "41 days 6 h", DATA.server.ssh_host_key_fingerprint!]) expect(identity.getByText(text)).toBeVisible();
    expect(identity.getAllByText("Not collected yet")).toHaveLength(2); // the hostname and the agent's version
    expect(identity.queryByText("Monthly cost")).toBeNull(); // the server leaves the cost out for this reader
  });

  it("shows the cost only when the server sends it", async () => {
    renderApp("/servers/s1", meWith("servers.view", "servers.costs"), serve({ ...DATA, cost: { monthly: "8.99", currency: "EUR", period: "month", amount: "8.99" } }));
    expect((await card("Identity")).getByText("EUR 8.99")).toBeVisible();
  });

  it("shows the resources and the four checks", async () => {
    renderApp("/servers/s1", VIEWER, serve());
    const resources = await card("Resources");
    expect(resources.getByText("5.8 / 12 GB")).toBeVisible();
    expect(resources.getByRole("progressbar", { name: "Disk" })).toHaveAttribute("aria-valuenow", "71");
    expect(resources.getByText("Passes 80% in about 21 days at this pace.")).toBeVisible();
    const checks = await card("Health checks");
    expect(checks.getAllByRole("listitem").map((row) => row.textContent)).toEqual([
      "PlatformRunning v1.3.1 and answering in 180 ms", "ReportsArriving on time.", expect.stringMatching(/^Backups.* 3\.8 GB$/), "CertificateExpires in 9 days.Renew now",
    ]);
  });

  it("a silent server says for how long, and a server that never reported shows no figures", async () => {
    renderApp("/servers/s1", VIEWER, serve({ ...DATA, resources: { ...DATA.resources, reported_at: null }, health: { ...DATA.health, reports: { last_received_at: "2026-12-27T15:00:00Z", fresh: false } } }));
    expect(await screen.findByText("Nothing received for 3 h")).toBeVisible();
    expect(screen.getByText("This server has not reported yet, so there is nothing to show.")).toBeVisible();
    expect(screen.queryByRole("progressbar")).toBeNull();
  });

  it("a server that does not answer is said on top, on every tab", async () => {
    const user = userEvent.setup();
    renderApp("/servers/s1", VIEWER, serve({ ...DATA, server: { ...DATA.server, state: "down" }, health: { ...DATA.health, platform: { ...DATA.health.platform, answering: false, response_ms: null } } }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Students of Client One may not reach their lessons.");
    await user.click(screen.getByRole("tab", { name: "Security & access" }));
    expect(screen.getByRole("alert")).toHaveTextContent("This server is not answering");
  });

  it("has the list's word: an open alert is a warning, and an old check is not Running", async () => {
    renderApp("/servers/s1", VIEWER, serve({ ...DATA, alerts: { critical: 0, warning: 1, info: 0 } }));
    expect(await screen.findByText("Warning")).toBeVisible();
    expect(screen.queryByText("Running")).toBeNull();
  });

  it("an old check is said as not known, never as answering", async () => {
    renderApp("/servers/s1", VIEWER, serve({ ...DATA, health: { ...DATA.health, platform: { ...DATA.health.platform, checked_at: "2026-12-27T15:00:00Z" } } }));
    expect(await screen.findByText(/^Not known now: the last check was /)).toBeVisible();
    expect(screen.getByText("Unknown")).toBeVisible();
  });

  it("an expired certificate says so, though its check failed; the version's date needs the recorded release", async () => {
    renderApp("/servers/s1", VIEWER, serve({ ...DATA, server: { ...DATA.server, installed_release_tag: "v1.3.0" }, certificate: { ...DATA.certificate, days_left: -2, error: "expired" } }));
    expect(await screen.findByText("It has expired.")).toBeVisible();
    expect(screen.queryByText(/^since /)).toBeNull();
  });

  it("actions nothing backs yet are in place and say Soon", async () => {
    renderApp("/servers/s1", VIEWER, serve());
    for (const name of ["Deploy…", "Restart services"]) expect(await screen.findByRole("button", { name })).toHaveAttribute("aria-disabled", "true");
  });

  it.each([
    ["Contabo", "en", "Open in Contabo", "https://my.contabo.com/"],
    [" contabo ", "ar", "افتح في Contabo", "https://my.contabo.com/"],
    ["Hetzner", "ar", "افتح في Hetzner", "https://console.hetzner.com/"],
    ["DigitalOcean", "en", "Open in DigitalOcean", "https://cloud.digitalocean.com/"],
  ] as const)("the provider %j opens its own console (%s)", async (provider, language, name, url) => {
    renderApp("/servers/s1", { ...VIEWER, language }, serve({ ...DATA, server: { ...DATA.server, provider } }));
    const link = await screen.findByRole("link", { name: (text) => text.replace(/[\u2068\u2069]/g, "") === name });
    expect(link).toHaveAttribute("href", url);
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
  });

  it.each([null, "", "Some host", "https://evil.example", "constructor"])("the provider %j is not known: no button, in either language", async (provider) => {
    for (const language of ["en", "ar"] as const) {
      renderApp("/servers/s1", { ...VIEWER, language }, serve({ ...DATA, server: { ...DATA.server, provider } }));
      expect(await screen.findByRole("heading", { name: "client-01-prod" })).toBeVisible();
      expect(screen.queryByRole("link", { name: /^(Open in|افتح في)/ })).toBeNull();
      expect(screen.queryByRole("button", { name: /^(Open in|افتح في)/ })).toBeNull();
      cleanup();
    }
  });

  it.each([["en", "Identity", "Provider's server ID", /The provider keeps billing for it while it is stopped\./], ["ar", "الهوية", "رقم السيرفر عند المزوّد", /المزوّد بيفضل يحاسب على السيرفر وهو واقف/]] as const)("names no provider in the words that every server shares (%s)", async (language, heading, label, billing) => {
    const other = { ...DATA, server: { ...DATA.server, provider: "Hetzner", provider_ref: "hz-77" } };
    renderApp("/servers/s1", { ...VIEWER, language }, serve(other));
    const identity = await card(heading);
    expect(identity.getByText(label).parentElement).toHaveTextContent("hz-77");
    expect(document.body.textContent).not.toContain("Contabo");
    cleanup();
    renderApp("/servers/s1?tab=danger", { ...VIEWER, language }, serve(other));
    expect(await screen.findByText(billing)).toBeVisible();
    expect(document.body.textContent).not.toContain("Contabo");
  });

  it("a server that cannot be loaded offers to try again", async () => {
    renderApp("/servers/s1", VIEWER, () => apiError(503, "unavailable"));
    expect(await screen.findByText("This server could not be loaded")).toBeVisible();
  });
});

describe("Server page: tabs", () => {
  it("offers only the tabs this person may read", async () => {
    renderApp("/servers/s1", VIEWER, serve());
    await card("Identity");
    expect(screen.getAllByRole("tab").map((tab) => tab.textContent)).toEqual(["Overview", "Backups", "Monitoring", "Security & access", "Danger zone"]);
  });

  it("lists the deploys with their result and length", async () => {
    const deploy = { id: "d1", tag: "v1.3.1", state: "verified", requested_by: "Moataz", created_at: NOW, started_at: "2026-12-12T14:40:00Z", finished_at: "2026-12-12T14:44:12Z" };
    const { fetch } = renderApp("/servers/s1?tab=deployments", meWith("servers.view", "deploy.uat", "clients.view"), serve(DATA, (url) => (url.pathname === "/api/deployments/" ? { results: [deploy] } : undefined)));
    expect(await screen.findByRole("row", { name: /v1\.3\.1/ })).toHaveTextContent("v1.3.112 Dec · 16:40MoatazDone4:12Open log");
    expect(requestsOf(fetch)).toContain("GET /api/deployments/?server=s1");
  });

  it("lists the backups and turns the page", async () => {
    const user = userEvent.setup();
    const run = DATA.health.backup.last_ok!;
    const none = { run: null, last_ok: null };
    renderApp("/servers/s1?tab=backups", VIEWER, serve(DATA, (url) => (url.pathname.endsWith("/page/backups/") ? { latest: { nightly: { run, last_ok: run }, predeploy: none, offsite: none }, results: [run, { ...run, stamp: "2026-12-26T00:00:00Z", ok: false }], page: Number(url.searchParams.get("page")), pages: 2, count: 32, page_size: 30 } : undefined)));
    expect(await screen.findByText("Showing 2 of 32.")).toBeVisible();
    expect(screen.getByText("Failed")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Next" }));
    await waitFor(() => expect(screen.getByRole("button", { name: "Next" })).toBeDisabled());
  });

  it("draws the charts, with a gap said in words, and the alerts only for who may read them", async () => {
    const at = Array.from({ length: 288 }, (_, index) => new Date(Date.parse(NOW) - (287 - index) * 300_000).toISOString());
    const metrics = { range: "24h", bucket_seconds: 300, at, series: { cpu_pct: at.map((_, index) => (index < 276 ? 10 : 30)), mem_pct: at.map(() => 48), disk_pct_max: at.map(() => 71), response_ms: at.map(() => null) } };
    const { fetch } = renderApp("/servers/s1?tab=monitoring", VIEWER, serve(DATA, (url) => (url.pathname.endsWith("/page/metrics/") ? metrics : undefined)));
    expect(within(await screen.findByRole("region", { name: "CPU" })).getByText("Now 30%, highest 30%.")).toBeInTheDocument();
    expect(within(screen.getByRole("region", { name: "CPU" })).getByText("now").parentElement).toHaveTextContent("20020814now"); // Cairo's hours, six apart
    expect(within(screen.getByRole("region", { name: "Response time (ms)" })).getByText("No data for this time.")).toBeVisible();
    expect(requestsOf(fetch).filter((line) => line.includes("/page/alerts/"))).toEqual([]);
  });

  it("the danger zone runs nothing", async () => {
    renderApp("/servers/s1?tab=danger", VIEWER, serve());
    for (const name of ["Restart server…", "Stop server…", "Rebuild server…"]) expect(await screen.findByRole("button", { name })).toHaveAttribute("aria-disabled", "true");
  });
});

describe("the page's words", () => {
  it("names the server's place and its cost in Arabic", async () => {
    expect(["EU · Nuremberg", "European Union 1 (Nuremberg)", "US-east-9", "Somewhere"].map((place) => regionText(place, "ar"))).toEqual(["أوروبا · نورمبرج", "أوروبا 1 (نورمبرج)", "US-east-9", "Somewhere"]);
    expect(regionText("EU · Nuremberg", "en")).toBe("EU · Nuremberg");
    renderApp("/servers/s1", { ...meWith("servers.view", "servers.costs"), language: "ar" }, serve({ ...DATA, cost: { monthly: "8.99", currency: "EUR", period: "month", amount: "8.99" } }));
    expect(await screen.findByText("8.99 يورو")).toBeVisible();
  });

  it("times, sizes and results", () => {
    expect([lasted(3 * 3600 + 12 * 60, "ar"), lasted(41 * 86400, "en"), lasted(20, "en")]).toEqual(["3 ساعات، 12 دقيقة", "41 days", "1 min"]);
    expect([sizeOf(3.8 * GB), sizeOf(900), clockOf("2026-12-12T14:40:00Z", "2026-12-12T14:44:02Z"), clockOf("2026-12-12T14:40:00Z", null)]).toEqual(["3.8 GB", "900 B", "4:02", null]);
    expect([resultOf({ state: "verified_rolled_back" }), resultOf({ state: "running" })]).toEqual([["warn", "Rolled back"], ["blue", "In progress"]]);
  });

  it("an activity line is a sentence in both languages", () => {
    const run = { at: NOW, code: "backup.finished", category: "backup", outcome: "success" as const, actor: null, params: { kind: "nightly", ok: true, size_bytes: 3.8 * GB } };
    expect(activityLine(run, "en")).toBe("The nightly backup finished: 3.8 GB.");
    expect(activityLine({ ...run, params: { kind: "nightly", ok: false } }, "ar")).toBe("النسخة الاحتياطية الليلية فشلت.");
    expect(activityLine({ ...run, code: "alert.opened", params: {} }, "ar")).toBe("تنبيه اتفتح");
    expect(activityLine({ ...run, code: "alert.opened", params: {} }, "en")).toBe("Alert opened");
    expect(activityLine({ ...run, code: "server.prepared", action_label: "Server is ready", params: {} }, "en")).toBe("Server is ready");
  });
});
