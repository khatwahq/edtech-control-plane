import { api } from "@/lib/api/api";

/** The six health states (design/observability.md §4), one list everywhere. */
export type HealthState = "unknown" | "ok" | "degraded" | "down" | "silent" | "maintenance";
/** A value's badge: its level, or stale (source older than three reports) or muted (in maintenance). */
export type Badge = "healthy" | "warning" | "critical" | "stale" | "muted";
export type Level = "warning" | "critical" | null;
export type Source = "probe" | "agent" | "panel";

export interface AlertCounts {
  critical: number;
  warning: number;
  info: number;
}

/** One row of the fleet overview (backend monitoring.status.fleet). */
export interface FleetRow {
  id: string;
  label: string;
  client_id: string | null;
  client_name: string | null;
  stage: string | null;
  provider: string;
  /** "" when none is recorded. */
  address: string;
  vcpu: number | null;
  ram_mb: number | null;
  disk_gb: number | null;
  status: string;
  state: HealthState;
  since: string | null;
  version: string | null;
  cpu_pct: number | null;
  mem_pct: number | null;
  disk_pct: number | null;
  p95_ms: number | null;
  errors_5xx_pct: number | null;
  uptime_30d: number | null;
  last_report_at: string | null;
  report_fresh: boolean;
  /** Whether the outside check is recent; an older server leaves it out. */
  probe_fresh?: boolean;
  alerts: AlertCounts;
  features_days_left: number | null;
  /** Whole days, 0 on the last one, negative once expired; null when no certificate was read. */
  certificate_days_left: number | null;
  renewal_date: string | null;
  worst: number;
  /**
   * Only for holders of servers.costs: the cost a month (a yearly cost divided by 12, by the server) and, as entered,
   * the amount billed each period.
   */
  monthly_cost?: { amount: string; currency: string; period: string; billed: string } | null;
}

export interface FleetStatus {
  results: FleetRow[];
  summary: {
    servers: number;
    by_state: Record<HealthState, number>;
    critical_alerts: number;
    warning_alerts: number;
    renewing_soon: number;
  };
  providers: string[];
  clients: { id: string; name: string }[];
  now: string;
}

export interface FleetFilters {
  state: string;
  client: string;
  provider: string;
}

export interface Limits {
  warning: number | null;
  critical: number | null;
  unit: string;
  lower_is_worse: boolean;
}

export interface ValueRow {
  key: string;
  name: string;
  value: string;
  detail: string;
  source: Source;
  checked_at: string | null;
  fresh: boolean;
  limits: Limits | null;
  badge: Badge;
  number: number | null;
}

export const STATUS_TABS = [
  "overview", "infrastructure", "database", "app", "errors", "security", "backups", "deploy", "jobs", "runtime", "limits",
] as const;
export type StatusTab = (typeof STATUS_TABS)[number];

export interface Container {
  name: string;
  image: string;
  digest: string;
  state: string;
  health: string;
  started_at: string | null;
  restarts: number | null;
  restarts_24h: number | null;
  cpu_pct: number | null;
  mem_used: number | null;
  mem_limit: number | null;
}

export interface ServerStatus {
  server: {
    id: string;
    label: string;
    status: string;
    archived: boolean;
    client_id: string | null;
    client_name: string | null;
    stage: string | null;
    domain: string;
    provider: string;
    provider_ref: string;
    plan: string;
    region: string;
    address: string;
    os: string;
    vcpu: number | null;
    ram_mb: number | null;
    disk_gb: number | null;
    renewal_date: string | null;
    ssh_host_key_fingerprint: string;
    installed_release_tag: string | null;
    drift: Record<string, { entered: number; reported: number }>;
    /** Only for holders of servers.costs. */
    cost?: { amount: string; currency: string; period: string; monthly: string } | null;
  };
  state: HealthState;
  since: string | null;
  target_error: string;
  last_check: string | null;
  last_report_at: string | null;
  last_probe_at: string | null;
  now: string;
  tabs: Record<Exclude<StatusTab, "limits">, ValueRow[]>;
  dots: Record<StatusTab, Level>;
  uptime: { "24h": number | null; "7d": number | null; "30d": number | null; "365d": number | null };
  outages: { started_at: string; ended_at: string | null; probe: string; cause: string; seconds: number }[];
  alerts: { kind: string; severity: string; text: string; opened_at: string; last_seen_at: string; acknowledged: boolean }[];
  containers: Container[];
  mounts: { path: string; used: number | null; total: number | null; inodes_used: number | null; inodes_total: number | null }[];
  network: { name: string; rx_bps: number | null; tx_bps: number | null; errors: number | null; drops: number | null }[];
  errors: { route: string; status: number; exception: string | null; count: number | null }[];
  backups: { kind: string; stamp: string; ok: boolean; size: number | null; dump_entries: number | null }[];
  maintenance: { started_at: string; planned_end: string; ended_at: string | null; reason: string; ended_by_system: boolean }[];
  release: {
    version: string | null;
    images: { name: string; digest: string }[];
    features: { version: number | null; state: string | null; expires_at: string | null; days_left: number | null; keys: string[] } | null;
  };
  deploys: unknown[];
}

export type ChartRange = "24h" | "7d" | "30d";
export type ChartGroup = "infrastructure" | "database" | "app" | "errors";

export interface History {
  range: ChartRange;
  group: ChartGroup;
  resolution: "report" | "hour";
  at: string[];
  series: Record<string, (number | null)[]>;
}

export const ROUTE_COLUMNS = ["route", "requests", "p95_ms", "mean_ms", "max_ms", "http_4xx", "http_5xx"] as const;
export type RouteColumn = (typeof ROUTE_COLUMNS)[number];

export interface RouteStat {
  route: string;
  requests: number;
  p95_ms: number;
  mean_ms: number;
  max_ms: number;
  http_4xx: number;
  http_5xx: number;
}

export interface RoutesPage {
  window: "hour" | "day";
  sort: RouteColumn;
  order: "asc" | "desc";
  page: number;
  pages: number;
  count: number;
  page_size: number;
  results: RouteStat[];
}

export interface RoutesQuery {
  id: string;
  window: "hour" | "day";
  sort: RouteColumn;
  order: "asc" | "desc";
  page: number;
}

const serverPath = (id: string) => `servers/${encodeURIComponent(id)}/status/`;

/** Read-only answers of the status pages (observability O4). Auto-refresh only ever calls these. */
export const statusApi = api.injectEndpoints({
  endpoints: (build) => ({
    getFleetStatus: build.query<FleetStatus, FleetFilters>({
      query: (filters) => ({ url: "monitoring/fleet/", params: Object.fromEntries(Object.entries(filters).filter(([, value]) => value)) }),
      // a row carries the server's own fields and its client's name and stage: a write to either shows here at once
      providesTags: ["Status", "Servers", "Clients"],
    }),
    getServerStatus: build.query<ServerStatus, string>({
      query: (id) => serverPath(id),
      providesTags: ["Status"],
    }),
    getServerHistory: build.query<History, { id: string; range: ChartRange; group: ChartGroup }>({
      query: ({ id, range, group }) => ({ url: `${serverPath(id)}history/`, params: { range, group } }),
      providesTags: ["Status"],
    }),
    getServerRoutes: build.query<RoutesPage, RoutesQuery>({
      query: ({ id, ...params }) => ({ url: `${serverPath(id)}routes/`, params }),
      providesTags: ["Status"],
    }),
  }),
});

export const { useGetFleetStatusQuery, useGetServerStatusQuery, useGetServerHistoryQuery, useGetServerRoutesQuery } = statusApi;
