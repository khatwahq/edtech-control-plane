import type { FleetRow, FleetStatus, History, RouteStat, RoutesPage, ServerStatus, ValueRow } from "@/features/status/statusApi";

/** Answers of the status endpoints for the page tests: invented servers and clients, the shapes the backend sends. */

export const NOW = "2026-12-07T10:00:00Z";
const minutesAgo = (minutes: number) => new Date(Date.parse(NOW) - minutes * 60_000).toISOString();

export function valueRow(overrides: Partial<ValueRow> = {}): ValueRow {
  return {
    key: "cpu", name: "CPU", value: "42 %", detail: "4 cores", source: "agent", checked_at: minutesAgo(2), fresh: true,
    limits: { warning: 80, critical: 95, unit: "%", lower_is_worse: false }, badge: "healthy", number: 42, ...overrides,
  };
}

export function fleetRow(overrides: Partial<FleetRow> = {}): FleetRow {
  return {
    id: "s1", label: "web-1", client_id: "c1", client_name: "Client A", stage: "production", provider: "Provider X", address: "", vcpu: null, ram_mb: null, disk_gb: null, certificate_days_left: null,
    status: "ready", state: "ok", since: null, version: "v1.9.0", cpu_pct: 31, mem_pct: 52, disk_pct: 40, p95_ms: 220,
    errors_5xx_pct: 0, uptime_30d: 99.98, last_report_at: minutesAgo(1), report_fresh: true,
    alerts: { critical: 0, warning: 0, info: 0 }, features_days_left: 200, renewal_date: null, worst: 0, ...overrides,
  };
}

export function fleetStatus(results: FleetRow[], costs = false): FleetStatus {
  return {
    results: costs ? results.map((row) => ({ monthly_cost: { amount: "26.99", currency: "EUR", period: "month", billed: "26.99" }, ...row })) : results,
    summary: {
      servers: results.length,
      by_state: { ok: 1, down: 1, silent: 0, degraded: 0, maintenance: 0, unknown: 0 },
      critical_alerts: 1, warning_alerts: 3, renewing_soon: 1,
    },
    providers: ["Provider X", "Provider Y"],
    clients: [{ id: "c1", name: "Client A" }, { id: "c2", name: "Client B" }],
    now: NOW,
  };
}

const EMPTY_TABS = {
  overview: [], infrastructure: [], database: [], app: [], errors: [], security: [], backups: [], deploy: [], jobs: [], runtime: [],
};

export function serverStatus(overrides: Partial<ServerStatus> = {}): ServerStatus {
  return {
    server: {
      id: "s1", label: "web-1", status: "ready", archived: false, client_id: "c1", client_name: "Client A", stage: "production",
      domain: "a.example.test", provider: "Provider X", provider_ref: "vm-1", plan: "small", region: "eu",
      address: "198.51.100.7", os: "Debian 13", vcpu: 4, ram_mb: 8192, disk_gb: 80, renewal_date: "2027-01-01",
      ssh_host_key_fingerprint: "SHA256:abc", installed_release_tag: "v1.9.0", drift: { vcpu: { entered: 4, reported: 6 } },
    },
    state: "ok", since: null, target_error: "", last_check: minutesAgo(2), last_report_at: minutesAgo(2),
    last_probe_at: minutesAgo(1), now: NOW,
    tabs: {
      ...EMPTY_TABS,
      overview: [valueRow({ key: "probe_http", name: "Site responds", value: "200 in 180 ms", source: "probe", limits: null })],
      infrastructure: [
        valueRow(),
        valueRow({ key: "disk", name: "Disk", value: "84 %", badge: "warning", limits: { warning: 80, critical: 90, unit: "%", lower_is_worse: false } }),
        valueRow({ key: "load", name: "Load", value: "1.2", badge: "stale", fresh: false, checked_at: minutesAgo(9), limits: null }),
      ],
      database: [valueRow({ key: "db_up", name: "Database reachable", value: "yes", limits: null })],
      app: [valueRow({ key: "app_p95", name: "p95 response time", value: "1450 ms", badge: "critical" })],
      errors: [valueRow({ key: "app_5xx", name: "Server errors", value: "0 %" })],
      security: [valueRow({ key: "sec", name: "Security updates", value: "3", badge: "muted" })],
      backups: [valueRow({ key: "backup_age", name: "Last backup", value: "5 h ago" })],
      deploy: [valueRow({ key: "version", name: "Installed version", value: "v1.9.0", source: "panel", limits: null })],
      jobs: [valueRow({ key: "queue", name: "Task queue", value: "0 waiting", limits: null })],
      runtime: [valueRow({ key: "clock", name: "Clock offset", value: "12 ms", limits: null })],
    },
    dots: {
      overview: null, infrastructure: "warning", database: null, app: "critical", errors: null, security: null, backups: null,
      deploy: null, jobs: null, runtime: null, limits: null,
    },
    uptime: { "24h": 100, "7d": 99.99, "30d": 99.95, "365d": 99.9 },
    outages: [{ started_at: minutesAgo(3000), ended_at: minutesAgo(2990), probe: "http", cause: "", seconds: 600 }],
    alerts: [{ kind: "rule.disk", severity: "warning", text: "Disk at 84 %", opened_at: minutesAgo(30), last_seen_at: minutesAgo(1), acknowledged: false }],
    containers: [{
      name: "backend", image: "platform/backend:v1.9.0", digest: "sha256:1", state: "running", health: "healthy",
      started_at: minutesAgo(600), restarts: 0, restarts_24h: 0, cpu_pct: 12, mem_used: 2 ** 29, mem_limit: 2 ** 31,
    }],
    mounts: [{ path: "/", used: 60 * 2 ** 30, total: 80 * 2 ** 30, inodes_used: 1, inodes_total: 100 }],
    network: [{ name: "active interfaces", rx_bps: 2048, tx_bps: 4096, errors: 0, drops: 0 }],
    errors: [],
    backups: [{ kind: "daily", stamp: minutesAgo(300), ok: true, size: 2 ** 30, dump_entries: 412 }],
    maintenance: [],
    release: {
      version: "v1.9.0", images: [{ name: "platform/backend", digest: "sha256:abcdef" }],
      features: { version: 3, state: "valid", expires_at: "2027-06-01T00:00:00Z", days_left: 176, keys: ["courses", "exams"] },
    },
    deploys: [],
    ...overrides,
  };
}

export function history(range: History["range"], group: History["group"], keys: string[]): History {
  return {
    range, group, resolution: range === "24h" ? "report" : "hour",
    at: [minutesAgo(2), minutesAgo(1)],
    series: Object.fromEntries(keys.map((key, index) => [key, [10 + index, range === "24h" ? 20 + index : 70 + index]])),
  };
}

export function route(index: number): RouteStat {
  return { route: `/api/things/${index}/`, requests: 100 + index, p95_ms: 1000 - index, mean_ms: 200, max_ms: 1500, http_4xx: 1, http_5xx: 0 };
}

export function routesPage(query: URLSearchParams, total = 24): RoutesPage {
  const page = Number(query.get("page") ?? "1");
  const all = Array.from({ length: total }, (_, index) => route(index + 1));
  return {
    window: (query.get("window") as RoutesPage["window"]) ?? "hour", sort: (query.get("sort") as RoutesPage["sort"]) ?? "p95_ms",
    order: (query.get("order") as RoutesPage["order"]) ?? "desc", page, pages: Math.max(1, Math.ceil(total / 10)), count: total,
    page_size: 10, results: all.slice((page - 1) * 10, page * 10),
  };
}
