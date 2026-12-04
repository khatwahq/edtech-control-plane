import {
  AlertTriangle, ArrowRight, Building2, CalendarClock, CircleCheck, Info, PackageX, ScrollText, Server, ShieldAlert,
} from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router";

import { BarChart } from "@/components/ui/bar-chart";
import { Badge } from "@/components/ui/badge";
import { StatCard } from "@/components/ui/stat-card";
import { auditReaders, clientReaders, releaseReaders, serverReaders, visibleNavItems } from "@/components/layout/navigation";
import { useAuditEventsQuery } from "@/features/audit/auditApi";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { type ClientFilters, type ServerFilters, useGetClientsQuery, useGetServersQuery } from "@/features/fleet/fleetApi";
import { ATTENTION_TEXT, ELIGIBILITY_TEXT } from "@/features/fleet/labels";
import { type ReleaseFilters, useGetReleasesQuery } from "@/features/releases/releasesApi";
import type { Me } from "@/lib/api/api";

const RENEWAL_DAYS = 30;
/** The most rows one list request returns (the server's max_page_size); the "needs attention" scan reads one such page. */
const SCAN = 200;

const NO_CLIENT_FILTER: ClientFilters = { search: "", stage: "", status: "", support_policy: "", kind: "", page: 1 };
const NO_SERVER_FILTER: ServerFilters = { status: "", provider: "", assigned: "", client: "", search: "", archived: "", page: 1 };
const NO_RELEASE_FILTER: ReleaseFilters = { search: "", prerelease: "", withdrawn: "", integrity_alert: "", page: 1 };

const any = (me: Me, keys: string[]) => keys.some((key) => hasPermission(me, key));

function when(value: string): string {
  return new Date(value).toLocaleString();
}

/** How many rows the server counts for these filters: one request of one row; undefined until it answers. */
function useClientCount(filters: Partial<ClientFilters>, skip: boolean) {
  return useGetClientsQuery({ ...NO_CLIENT_FILTER, ...filters, page_size: 1 }, { skip }).currentData?.count;
}
function useServerCount(filters: Partial<ServerFilters>, skip: boolean) {
  return useGetServersQuery({ ...NO_SERVER_FILTER, ...filters, page_size: 1 }, { skip }).currentData?.count;
}
function useReleaseCount(filters: Partial<ReleaseFilters>, skip: boolean) {
  return useGetReleasesQuery({ ...NO_RELEASE_FILTER, ...filters, page_size: 1 }, { skip }).currentData?.count;
}

function Panel({ title, id, children, action }: { title: string; id: string; children: ReactNode; action?: ReactNode }) {
  return (
    <section aria-labelledby={id} className="rounded-card border border-border bg-surface p-5 shadow-card">
      <div className="mb-4 flex items-center justify-between gap-3">
        <h2 id={id} className="text-body font-semibold text-ink">{title}</h2>
        {action}
      </div>
      {children}
    </section>
  );
}

function daysUntil(day: string): number {
  const today = new Date();
  today.setHours(0, 0, 0, 0);
  return Math.round((new Date(`${day}T00:00:00`).getTime() - today.getTime()) / 86_400_000);
}

interface Attention {
  key: string;
  to: string;
  name: string;
  reason: string;
  tone: "error" | "warning" | "info";
}

/**
 * Home: a dashboard of what this user may read. Every number comes from the existing list endpoints (a count request
 * of one row per figure); a section the user has no read permission for is not requested and not shown, and nothing
 * shows a number the server has not sent. The permission list lives on My account.
 */
export function OverviewPage() {
  const me = useMe();
  const readsClients = any(me, clientReaders);
  const readsServers = any(me, serverReaders);
  const readsReleases = any(me, releaseReaders);
  const readsAudit = any(me, auditReaders);
  const pages = visibleNavItems(me).filter((item) => item.to !== "/");
  const roles = Array.isArray(me.roles) ? me.roles : [];
  const pending = Array.isArray(me.pending_permissions) ? me.pending_permissions : [];

  const clientsOpen = useClientCount({}, !readsClients);
  const uat = useClientCount({ stage: "uat" }, !readsClients);
  const live = useClientCount({ stage: "live" }, !readsClients);
  const active = useClientCount({ status: "active" }, !readsClients);
  const suspended = useClientCount({ status: "suspended" }, !readsClients);
  const archived = useClientCount({ status: "archived" }, !readsClients);
  const clientScan = useGetClientsQuery({ ...NO_CLIENT_FILTER, status: "active", page_size: SCAN }, { skip: !readsClients }).currentData;

  const planned = useServerCount({ status: "planned" }, !readsServers);
  const provisioned = useServerCount({ status: "provisioned" }, !readsServers);
  const ready = useServerCount({ status: "ready" }, !readsServers);
  const decommissioned = useServerCount({ status: "decommissioned" }, !readsServers);
  const serverScan = useGetServersQuery({ ...NO_SERVER_FILTER, page_size: SCAN }, { skip: !readsServers }).currentData;

  const alerts = useReleaseCount({ integrity_alert: "true" }, !readsReleases);
  const withdrawn = useReleaseCount({ withdrawn: "true" }, !readsReleases);

  const audit = useAuditEventsQuery(
    { actor: "", action: "", target_type: "", target_id: "", outcome: "", since: "", until: "", cursor: "", page_size: "8" },
    { skip: !readsAudit },
  );

  const scannedClients = clientScan && Array.isArray(clientScan.results) ? clientScan.results : undefined;
  const scannedServers = serverScan && Array.isArray(serverScan.results) ? serverScan.results : undefined;
  const noUpdates = scannedClients?.filter((client) => !client.update_eligibility?.allowed);

  const attention: Attention[] = [];
  for (const client of scannedClients ?? []) {
    if (client.pin_attention) {
      attention.push({ key: `pin-${client.id}`, to: `/clients?client=${encodeURIComponent(client.id)}`, name: client.name,
        reason: `Pinned release ${client.pinned_release_tag ?? ""}: ${ATTENTION_TEXT[client.pin_attention]}`, tone: "error" });
    }
  }
  for (const client of noUpdates ?? []) {
    attention.push({ key: `elig-${client.id}`, to: `/clients?client=${encodeURIComponent(client.id)}`, name: client.name,
      reason: ELIGIBILITY_TEXT[client.update_eligibility.reason] ?? client.update_eligibility.reason, tone: "warning" });
  }
  for (const server of scannedServers ?? []) {
    const to = `/servers?server=${encodeURIComponent(server.id)}`;
    if (server.installed_attention) {
      attention.push({ key: `inst-${server.id}`, to, name: server.label,
        reason: `Installed release ${server.installed_release_tag ?? ""}: ${ATTENTION_TEXT[server.installed_attention]}`, tone: "error" });
    }
    if (server.renewal_date && server.status !== "decommissioned") {
      const days = daysUntil(server.renewal_date);
      if (days <= RENEWAL_DAYS) {
        attention.push({ key: `renew-${server.id}`, to, name: server.label, tone: days < 0 ? "error" : "info",
          reason: days < 0 ? `Renewal date passed ${-days} ${-days === 1 ? "day" : "days"} ago.`
            : days === 0 ? "Renews today." : `Renews in ${days} ${days === 1 ? "day" : "days"}.` });
      }
    }
  }
  const scanned = (readsClients ? Boolean(scannedClients) : true) && (readsServers ? Boolean(scannedServers) : true);
  const partial = (clientScan && clientScan.count > SCAN) || (serverScan && serverScan.count > SCAN);
  const anyData = readsClients || readsServers || readsReleases || readsAudit;

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <header className="space-y-1">
        <h1 className="text-h3 font-semibold text-ink">Welcome, {me.name || me.email}</h1>
        <p className="text-label text-ink-muted-on-soft">
          Signed in{roles.length ? ` with ${roles.length === 1 ? "the role" : "the roles"} ${roles.map((role) => role.name).join(", ")}` : ", with no role"}.
        </p>
      </header>

      {(me.dangerous_suspended_until || pending.length > 0) && (
        <ul aria-label="Account notices" className="space-y-2 text-label text-ink">
          {me.dangerous_suspended_until ? (
            <li className="flex items-start gap-2 rounded-control border border-info bg-info-soft p-3">
              <Info aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-info" />
              Dangerous permissions are suspended until {when(me.dangerous_suspended_until)}.
            </li>
          ) : null}
          {pending.map((grant) => (
            <li key={`${grant.key}:${grant.scope}`} className="flex items-start gap-2 rounded-control border border-info bg-info-soft p-3">
              <CalendarClock aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-info" />
              <span><span className="font-mono">{grant.key}</span> ({grant.scope}) takes effect {when(grant.effective_at)}.</span>
            </li>
          ))}
        </ul>
      )}

      {anyData && (
        <section aria-label="Key figures" className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          {readsClients && (
            <StatCard icon={Building2} label="Clients" value={clientsOpen} to="/clients"
              detail={live === undefined || uat === undefined ? undefined : `${live} live · ${uat} in UAT`} />
          )}
          {readsServers && (
            <StatCard icon={Server} label="Servers ready" value={ready} tone="success" to="/servers"
              detail={planned === undefined || provisioned === undefined ? undefined : `${planned} planned · ${provisioned} provisioned`} />
          )}
          {readsReleases && (
            <StatCard icon={ShieldAlert} label="Releases with an integrity alert" value={alerts} tone={alerts ? "error" : "success"}
              to="/releases?integrity_alert=true" detail={withdrawn === undefined ? undefined : `${withdrawn} withdrawn`} />
          )}
          {readsClients && (
            <StatCard icon={PackageX} label="Active clients without updates" value={noUpdates?.length} tone={noUpdates?.length ? "warning" : "success"}
              detail={clientScan && clientScan.count > SCAN ? `Of the first ${SCAN} active clients` : "Update eligibility, display only"} />
          )}
        </section>
      )}

      {(readsClients || readsServers) && (
        <div className="grid gap-4 lg:grid-cols-2">
          {readsClients && (
            <Panel title="Clients by stage and status" id="clients-chart">
              {[uat, live, active, suspended, archived].some((value) => value === undefined)
                ? <div role="status" aria-label="Loading client figures" className="h-32 animate-pulse rounded-control bg-surface-soft" />
                : <BarChart label="Clients by stage and status" bars={[
                  { label: "UAT", value: uat!, tone: "info" },
                  { label: "Live", value: live!, tone: "primary" },
                  { label: "Active", value: active!, tone: "success" },
                  { label: "Suspended", value: suspended!, tone: "warning" },
                  { label: "Archived", value: archived!, tone: "muted" },
                ]} />}
            </Panel>
          )}
          {readsServers && (
            <Panel title="Servers by status" id="servers-chart">
              {[planned, provisioned, ready, decommissioned].some((value) => value === undefined)
                ? <div role="status" aria-label="Loading server figures" className="h-32 animate-pulse rounded-control bg-surface-soft" />
                : <BarChart label="Servers by status" bars={[
                  { label: "Planned", value: planned!, tone: "info" },
                  { label: "Provisioned", value: provisioned!, tone: "primary" },
                  { label: "Ready", value: ready!, tone: "success" },
                  { label: "Decommissioned", value: decommissioned!, tone: "muted" },
                ]} />}
            </Panel>
          )}
        </div>
      )}

      <div className="grid gap-4 lg:grid-cols-2">
        {(readsClients || readsServers) && (
          <Panel title="Needs attention" id="attention-heading">
            {!scanned ? <div role="status" aria-label="Loading what needs attention" className="h-24 animate-pulse rounded-control bg-surface-soft" />
              : attention.length ? (
                <ul className="divide-y divide-border">
                  {attention.map((item) => (
                    <li key={item.key}>
                      <Link to={item.to} className="flex items-start gap-3 py-2.5 hover:bg-surface-soft/60">
                        <AlertTriangle aria-hidden="true" className={`mt-0.5 h-4 w-4 shrink-0 ${item.tone === "error" ? "text-error" : item.tone === "warning" ? "text-warning" : "text-info"}`} />
                        <span className="min-w-0">
                          <span className="block text-label font-medium text-primary">{item.name}</span>
                          <span className="block text-caption text-ink-muted">{item.reason}</span>
                        </span>
                      </Link>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="flex items-center gap-2 text-label text-ink"><CircleCheck aria-hidden="true" className="h-4 w-4 text-success" />Nothing needs attention.</p>
              )}
            {partial && <p className="mt-3 text-caption text-ink-muted">Checked the first {SCAN} active clients and servers.</p>}
          </Panel>
        )}
        {readsAudit && (
          <Panel title="Recent activity" id="audit-heading"
            action={<Link to="/audit" className="inline-flex items-center gap-1 text-label font-medium text-primary hover:underline">Audit log<ArrowRight aria-hidden="true" className="h-4 w-4 rtl:-scale-x-100" /></Link>}>
            {audit.isError ? <p className="text-label text-ink">Could not load the audit log.</p>
              : !audit.currentData ? <div role="status" aria-label="Loading recent activity" className="h-24 animate-pulse rounded-control bg-surface-soft" />
              : !audit.currentData.results?.length ? <p className="text-label text-ink">No events yet.</p>
              : (
                <ul aria-label="Recent audit events" className="divide-y divide-border">
                  {audit.currentData.results.slice(0, 8).map((event) => (
                    <li key={event.seq} className="flex items-start gap-3 py-2.5">
                      <ScrollText aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-ink-muted" />
                      <span className="min-w-0 flex-1">
                        <span className="block truncate text-label text-ink"><span className="font-mono">{event.action}</span> · {event.actor_label || "system"}</span>
                        <span className="block text-caption text-ink-muted">{when(event.created_at)}</span>
                      </span>
                      <Badge tone={event.outcome === "success" ? "success" : event.outcome === "denied" ? "error" : "muted"}>{event.outcome}</Badge>
                    </li>
                  ))}
                </ul>
              )}
          </Panel>
        )}
      </div>

      <section aria-labelledby="pages-heading" className="space-y-2">
        <h2 id="pages-heading" className="text-body font-semibold text-ink">Your pages</h2>
        <ul className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
          {[...pages, { label: "My account and security", to: "/account" }].map(({ label, to }) => (
            <li key={to}>
              <Link to={to} className="flex items-center justify-between rounded-card border border-border bg-surface px-4 py-3 text-label font-medium text-primary hover:bg-surface-soft">
                {label}
                <ArrowRight aria-hidden="true" className="h-4 w-4 rtl:-scale-x-100" />
              </Link>
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}
