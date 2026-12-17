import {
  ArrowRight, Building2, CalendarClock, Info, PackageX, ScrollText, Server, ShieldAlert,
} from "lucide-react";
import { lazy, Suspense, type ReactNode } from "react";
import { Link } from "react-router";

import InfoCard from "@/components/crm/InfoCard";
import { Table, TableHeader, TableRow, TableHead, TableBody, TableCell } from "@/components/ui/table";
import { Badge } from "@/components/ui/badge";
import { QueryError } from "@/components/ui/query-error";
import { auditReaders, clientReaders, releaseReaders, serverReaders } from "@/components/layout/navigation";
import { useAuditEventsQuery } from "@/features/audit/auditApi";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { type ClientFilters, type ServerFilters, useGetClientsQuery, useGetServersQuery } from "@/features/fleet/fleetApi";
import { ATTENTION_TEXT, ELIGIBILITY_TEXT } from "@/features/fleet/labels";
import { type ReleaseFilters, useGetReleasesQuery } from "@/features/releases/releasesApi";
import type { Me } from "@/lib/api/api";
import { formatExact } from "@/lib/datetime";

const BarChartCard = lazy(() => import("@/components/crm/BarChartCard"));
const DoughnutChartCard = lazy(() => import("@/components/crm/DoughnutChartCard"));

const RENEWAL_DAYS = 30;
/** The most rows one list request returns (the server's max_page_size); the "needs attention" scan reads one such page. */
const SCAN = 200;

const NO_CLIENT_FILTER: ClientFilters = { search: "", stage: "", status: "", support_policy: "", kind: "", page: 1 };
const NO_SERVER_FILTER: ServerFilters = { status: "", provider: "", assigned: "", client: "", search: "", archived: "", page: 1 };
const NO_RELEASE_FILTER: ReleaseFilters = { search: "", prerelease: "", withdrawn: "", integrity_alert: "", page: 1 };

const any = (me: Me, keys: string[]) => keys.some((key) => hasPermission(me, key));

function when(value: string): string {
  return formatExact(value);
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
    <section aria-labelledby={id} className="rounded-2xl border border-ui-line bg-ui-card p-5 w-full">
      <div className="flex items-center justify-between gap-3 mb-3">
        <h2 id={id} className="text-[15px] font-semibold text-ui-ink capitalize">{title}</h2>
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
    <div className="container my-5">
      <header className="mb-5">
        <h1 className="font-ui-display text-2xl font-semibold text-ui-ink">Welcome, {me.name || me.email}</h1>
        <p className="text-sm text-ui-ink-soft">
          Signed in{roles.length ? ` with ${roles.length === 1 ? "the role" : "the roles"} ${roles.map((role) => role.name).join(", ")}` : ", with no role"}.
        </p>
      </header>

      {(me.dangerous_suspended_until || pending.length > 0) && (
        <ul aria-label="Account notices" className="mb-5 space-y-2">
          {me.dangerous_suspended_until ? (
            <li className="flex items-start gap-2 rounded-xl bg-ui-tint-primary p-3 text-sm text-ui-ink">
              <Info aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-ui-primary-ink" />
              Dangerous permissions are suspended until {when(me.dangerous_suspended_until)}.
            </li>
          ) : null}
          {pending.map((grant) => (
            <li key={`${grant.key}:${grant.scope}`} className="flex items-start gap-2 rounded-xl bg-ui-tint-primary p-3 text-sm text-ui-ink">
              <CalendarClock aria-hidden="true" className="mt-0.5 h-4 w-4 shrink-0 text-ui-primary-ink" />
              <span><span className="font-mono">{grant.key}</span> ({grant.scope}) takes effect {when(grant.effective_at)}.</span>
            </li>
          ))}
        </ul>
      )}

      {anyData && (
        <section aria-label="Key figures" className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-2">
          {readsClients && (
            <InfoCard icon={<Building2 aria-hidden="true" />} tone="primary" name="Clients" value={clientsOpen} to="/clients"
              detail={live === undefined || uat === undefined ? undefined : `${live} live · ${uat} in UAT`} />
          )}
          {readsServers && (
            <InfoCard icon={<Server aria-hidden="true" />} tone="yellow" name="Servers ready" value={ready} to="/servers"
              detail={planned === undefined || provisioned === undefined ? undefined : `${planned} planned · ${provisioned} provisioned`} />
          )}
          {readsReleases && (
            <InfoCard icon={<ShieldAlert aria-hidden="true" />} tone="red" name="Releases with an integrity alert" value={alerts}
              to="/releases?integrity_alert=true" detail={withdrawn === undefined ? undefined : `${withdrawn} withdrawn`} />
          )}
          {readsClients && (
            <InfoCard icon={<PackageX aria-hidden="true" />} tone="green" name="Active clients without updates" value={noUpdates?.length}
              detail={clientScan && clientScan.count > SCAN ? `Of the first ${SCAN} active clients` : "Update eligibility, display only"} />
          )}
        </section>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-3 my-5 gap-2">
        {(readsClients || readsServers) && (
          <div className="lg:col-span-2 min-w-0 space-y-2">
            {readsServers && (
              <Suspense fallback={<div className="h-80 bg-ui-sunken rounded animate-pulse" />}>
                <BarChartCard title="Servers by status"
                  series={[["Planned", planned], ["Provisioned", provisioned], ["Ready", ready], ["Decommissioned", decommissioned]]} />
              </Suspense>
            )}
            <Panel title="Needs attention" id="attention-heading">
              <Table>
                <TableHeader><TableRow><TableHead>Record</TableHead><TableHead>Reason</TableHead></TableRow></TableHeader>
                <TableBody>
                  {!scanned ? (
                    <TableRow><TableCell colSpan={2} className="text-center py-4">
                      <span role="status" aria-label="Loading what needs attention">Loading...</span>
                    </TableCell></TableRow>
                  ) : attention.length ? attention.map((item) => (
                    <TableRow key={item.key}>
                      <TableCell><Link className="font-medium text-ui-primary-ink hover:underline" to={item.to}>{item.name}</Link></TableCell>
                      <TableCell className="whitespace-normal">
                        <Badge className={item.tone === "error" ? "border-none bg-ui-bad-bg text-ui-bad shadow-none hover:bg-ui-bad-bg" :
                          item.tone === "warning" ? "border-none bg-ui-warn-bg text-ui-warn shadow-none hover:bg-ui-warn-bg" : "border-none bg-ui-tint-primary text-ui-primary-ink shadow-none hover:bg-ui-tint-primary"}>
                          {item.reason}
                        </Badge>
                      </TableCell>
                    </TableRow>
                  )) : (
                    <TableRow><TableCell colSpan={2} className="text-center py-4">Nothing needs attention.</TableCell></TableRow>
                  )}
                </TableBody>
              </Table>
              {partial && <p className="mt-3 text-sm text-ui-ink-muted">Checked the first {SCAN} active clients and the first {SCAN} servers.</p>}
            </Panel>
          </div>
        )}
        {(readsClients || readsAudit) && (
          <div className="col-span-1 mt-2 lg:mt-0 min-w-0 space-y-2">
            {readsClients && (
              <Suspense fallback={<div className="h-60 bg-ui-sunken rounded animate-pulse" />}>
                <DoughnutChartCard title="Clients by status" legendTitle="Clients" noun="clients" datasetLabel="Clients by status"
                  values={[["Active", active], ["Suspended", suspended], ["Archived", archived]]} />
              </Suspense>
            )}
            {readsAudit && (
              <Panel title="Recent activity" id="audit-heading"
                action={<Link to="/audit" className="inline-flex items-center gap-1 text-sm font-medium text-ui-primary-ink hover:underline">Audit log<ArrowRight aria-hidden="true" className="h-4 w-4" /></Link>}>
                {audit.isError ? <QueryError title="Could not load the audit log." error={audit.error} retry={audit.refetch} />
                  : !audit.currentData ? <div role="status" aria-label="Loading recent activity" className="flex items-center justify-center h-[200px]">Loading activity...</div>
                  : !audit.currentData.results?.length ? <p className="text-ui-ink-muted text-center py-4">No events yet.</p>
                  : (
                    <ul aria-label="Recent audit events" className="space-y-5">
                      {audit.currentData.results.slice(0, 8).map((event) => (
                        <li key={event.seq} className="flex justify-between items-center gap-2">
                          <div className="flex space-x-2 items-center min-w-0">
                            <div className="rounded-full h-10 w-10 shrink-0 flex items-center justify-center bg-ui-sunken text-ui-ink-soft">
                              <ScrollText aria-hidden="true" className="h-5 w-5" />
                            </div>
                            <div className="min-w-0">
                              <h3 className="break-words text-ui-ink">{event.action} · {event.actor_label || "system"}</h3>
                              <p className="text-sm text-ui-ink-muted">{when(event.created_at)}</p>
                            </div>
                          </div>
                          <Badge className={event.outcome === "success" ? "border-none bg-ui-good-bg text-ui-good shadow-none hover:bg-ui-good-bg"
                            : event.outcome === "denied" ? "border-none bg-ui-bad-bg text-ui-bad shadow-none hover:bg-ui-bad-bg" : "border-none bg-ui-sunken text-ui-ink-soft shadow-none hover:bg-ui-sunken"}>{event.outcome}</Badge>
                        </li>
                      ))}
                    </ul>
                  )}
              </Panel>
            )}
          </div>
        )}
      </div>

    </div>
  );
}
