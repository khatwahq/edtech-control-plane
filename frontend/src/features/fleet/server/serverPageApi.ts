import type { Deployment } from "@/features/deployments/deploymentsApi";
import type { HealthState } from "@/features/status/statusApi";
import { api } from "@/lib/api/api";

type N = number | null;
type S = string | null;

/** One reported backup run (backend monitoring.server_page._run). */
export interface BackupRun { kind: "nightly" | "predeploy" | "offsite"; stamp: string; ok: boolean; size_bytes: N; dump_entries: N; reported_at: string }

/** `GET servers/<id>/page/`. A null is a value nobody stored, never a zero. */
export interface ServerPageData {
  server: {
    id: string; label: string; status: string; state: HealthState; archived: boolean; client_id: S; client_name: S; client_stage: S; client_kind: S; domains: string[];
    hostname: S; agent_version: S; provider: S; provider_ref: S; plan: S; vcpu: N; ram_mb: N; disk_gb: N; os: S; reported_os: S; region: S; address: S; added_at: string;
    renewal_date: S; ssh_host_key_fingerprint: S; installed_release_tag: S; version_since: S; uptime_s: N;
  };
  /** false: this reader may not see what Contabo says; `provider` is null then. */
  provider_access: boolean;
  /** This server's open alerts, where the answer carries them. */
  alerts?: { critical: number; warning: number; info: number };
  provider: { instance_id: S; status: S; product_name: S; region_name: S; data_center: S; vcpu: N; ram_mb: N; disk_mb: N; created_date: S; cancel_date: S; fetched_at: S; matched_by: S; ambiguous: boolean } | null;
  resources: {
    reported_at: S; fresh: boolean; uptime_s: N;
    cpu: { used_pct: N; cores: N; load1: N; load5: N; load15: N };
    memory: { used_bytes: N; total_bytes: N };
    disk: { used_pct_max: N; fullest_used_bytes: N; fullest_total_bytes: N; forecast: Forecast };
  };
  health: {
    platform: { installed_version: S; reported_version: S; answering: boolean | null; response_ms: N; checked_at: S };
    reports: { last_received_at: S; fresh: boolean };
    backup: { last_ok: BackupRun | null };
  };
  security: { reported_at: S; fresh: boolean; firewall_active: boolean | null; public_ports: (number | string)[] | null; updates_pending: N; reboot_required: boolean | null };
  certificate: { domain: S; expires_at: S; days_left: N; checked_at: S; error: S; names_missing: string[] | null; renewal_timer_enabled: boolean | null };
  not_collected: string[];
  /** Only with servers.costs. */
  cost?: { monthly: string; currency: string; period: string; amount: string } | null;
  now: string;
}
/** When the fullest disk passes the threshold, at the pace of the last month. */
export interface Forecast { threshold_pct: number; status: "passed" | "growing" | "not_growing" | "not_enough_data"; days: N; basis_days: number }

export interface ServerBackups {
  latest: Record<BackupRun["kind"], { run: BackupRun | null; last_ok: BackupRun | null }>;
  results: BackupRun[]; page: number; pages: number; count: number; page_size: number;
}
export interface ServerMetrics { range: "24h" | "7d"; bucket_seconds: number; at: string[]; series: Record<string, (number | null)[]> }
export interface ServerAlerts {
  results: { id: string; kind: string; severity: "critical" | "warning" | "info"; state: "open" | "acknowledged" | "resolved"; opened_at: string; resolved_at: S; duration_s: number }[];
  page: number; pages: number; count: number;
}
export type ActivityFilter = "all" | "deploy" | "access" | "backup";
export interface ServerActivityItem { at: string; code: string; /** The audit log's English words; an older server leaves them out. */ action_label?: string; category: S; outcome: "success" | "refused"; actor: S; params: Record<string, unknown> }
export interface ServerActivity { results: ServerActivityItem[]; page: number; has_more: boolean; ended_early: boolean }

const at = (id: string) => `servers/${encodeURIComponent(id)}/page/`;

const serverPageApi = api.injectEndpoints({
  endpoints: (build) => ({
    getServerPage: build.query<ServerPageData, string>({ query: at, providesTags: ["Status", "Servers"] }),
    getServerBackups: build.query<ServerBackups, { id: string; page: number }>({ query: ({ id, page }) => ({ url: `${at(id)}backups/`, params: { kind: "dump", page } }), providesTags: ["Status"] }),
    getServerMetrics: build.query<ServerMetrics, { id: string; range: "24h" | "7d" }>({ query: ({ id, range }) => ({ url: `${at(id)}metrics/`, params: { range } }), providesTags: ["Status"] }),
    getServerAlerts: build.query<ServerAlerts, { id: string; page: number }>({ query: ({ id, page }) => ({ url: `${at(id)}alerts/`, params: { page } }), providesTags: ["Alerts"] }),
    getServerActivity: build.query<ServerActivity, { id: string; filter: ActivityFilter; page: number }>({ query: ({ id, filter, page }) => ({ url: `${at(id)}activity/`, params: { filter, page } }), providesTags: ["Status", "Servers", "Deployments"] }),
    getServerDeployments: build.query<{ results: Deployment[] }, string>({ query: (server) => ({ url: "deployments/", params: { server } }), providesTags: ["Deployments"] }),
  }),
});

export const { useGetServerPageQuery, useGetServerBackupsQuery, useGetServerMetricsQuery, useGetServerAlertsQuery, useGetServerActivityQuery, useGetServerDeploymentsQuery } = serverPageApi;
