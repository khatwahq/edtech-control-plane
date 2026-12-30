import { AlertTriangle, ChevronRight, RefreshCw } from "lucide-react";
import { useState } from "react";
import { Link, useParams } from "react-router";

import { PageHeader } from "@/components/crm/PageHeader";
import { Button } from "@/components/ui/button";
import { QueryError } from "@/components/ui/query-error";
import { SelectField } from "@/components/ui/select-field";
import { SeverityBadge } from "@/components/ui/severity-badge";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { RelativeTime } from "@/components/ui/when";
import { useAppDispatch } from "@/app/hooks";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { api } from "@/lib/api/api";
import { cn } from "@/lib/utils";

import { REFRESH_OPTIONS, TAB_LABELS, worstSeverity } from "./format";
import { StateBadge } from "./parts";
import { STATUS_TABS, type StatusTab, useGetServerStatusQuery } from "./statusApi";
import { TabPanel } from "./tabs";

/** The underline tabs of the CRM's detail pages (pages/users/UserDetails.tsx), in the Khatwa primary. */
const TAB_TRIGGER = "relative h-9 shrink-0 rounded-none bg-transparent px-0 text-sm font-normal text-gray-600 data-[state=active]:bg-transparent data-[state=active]:font-medium data-[state=active]:text-primary-text data-[state=active]:shadow-none data-[state=active]:after:absolute data-[state=active]:after:-bottom-1 data-[state=active]:after:h-[2px] data-[state=active]:after:w-full data-[state=active]:after:bg-primary";

/**
 * A server's system status (design/observability.md §7.2), laid out like the owner's reference screenshots: the
 * reachability state and the worst open alert in the header, as two separate badges, with the last check, stage and auto-refresh, eleven tabs with a dot where something is wrong, value
 * rows with their source and limits, 24 h / 7 d / 30 d charts and the tables. Read with a server reader's
 * permission; nothing here downloads or copies data, and no business number appears (those are O5's).
 */
export function ServerStatusPage() {
  const { id = "" } = useParams();
  const me = useMe();
  const dispatch = useAppDispatch();
  const [refresh, setRefresh] = useState("60000");
  const [tab, setTab] = useState<StatusTab>("overview");
  const poll = Number(refresh);
  const status = useGetServerStatusQuery(id, { pollingInterval: poll });
  const data = status.currentData;
  const worst = data
    ? worstSeverity({
      critical: data.alerts.filter((alert) => alert.severity === "critical").length,
      warning: data.alerts.filter((alert) => alert.severity === "warning").length,
    })
    : null;

  function refreshNow() {
    // the page's own answers only: the status, and the charts and routes of the open tab
    dispatch(api.util.invalidateTags(["Status", "Limits"]));
  }

  return (
    <section className="container min-w-0 space-y-4">
      <PageHeader title="Server status" />
      <nav aria-label="Breadcrumb" className="flex items-center gap-1 text-sm text-gray-500">
        <Link to="/servers" className="hover:text-primary-text hover:underline">Servers</Link>
        <ChevronRight aria-hidden="true" className="h-4 w-4" />
        <span className="text-gray-700">{data?.server.label ?? "Server"}</span>
      </nav>

      <header className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-border bg-white px-5 py-4 shadow-sm">
        <div className="min-w-0 space-y-2">
          <h1 className="flex flex-wrap items-center gap-2 text-2xl font-semibold text-gray-900">
            {data && (data.state !== "ok" || worst) && (
              <AlertTriangle aria-hidden="true" className={cn("h-5 w-5", worst === "critical" || data.state === "down" ? "text-red-600" : "text-amber-800")} />
            )}
            System status
          </h1>
          {/* Two facts, side by side: whether the server answers (the six states of §4) and its worst open alert. */}
          <dl className="flex flex-wrap items-center gap-x-5 gap-y-2 text-sm">
            <div className="flex items-center gap-2">
              <dt className="text-gray-600">Reachability</dt>
              <dd>{data ? <StateBadge state={data.state} className="text-sm" /> : <Skeleton className="h-6 w-24" />}</dd>
            </div>
            <div className="flex items-center gap-2">
              <dt className="text-gray-600">Worst open alert</dt>
              <dd>
                {!data ? <Skeleton className="h-6 w-24" /> : worst ? <SeverityBadge severity={worst} className="text-sm" /> : <span className="text-gray-600">None</span>}
              </dd>
            </div>
          </dl>
          {data && (
            <p className="text-sm text-gray-600">
              <span className="font-medium text-gray-900">{data.server.label}</span>
              {data.server.client_name ? ` · ${data.server.client_name}` : " · no client"}
              {" · "}last check <RelativeTime value={data.last_check} now={data.now} />
              {" · "}stage: <span className="font-medium text-gray-900">{data.server.stage ?? "—"}</span>
              {data.server.archived && " · archived"}
            </p>
          )}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button asChild variant="outline"><Link to={`/servers?server=${encodeURIComponent(id)}`}>Server details</Link></Button>
          <span id="refresh-label" className="text-sm text-gray-500">Auto-refresh</span>
          <SelectField aria-label="Auto-refresh" value={refresh} onValueChange={setRefresh} options={REFRESH_OPTIONS} className="h-9 w-28" />
          <Button type="button" variant="outline" onClick={refreshNow} disabled={status.isFetching}>
            <RefreshCw aria-hidden="true" className={cn("h-4 w-4", status.isFetching && "animate-spin")} />
            Refresh
          </Button>
        </div>
      </header>

      {status.isError ? (
        <QueryError title="Could not load the system status" error={status.error} retry={status.refetch} />
      ) : !data ? (
        <div role="status" aria-label="Loading the system status" className="space-y-3">
          <Skeleton className="h-10 w-full" />
          {Array.from({ length: 4 }, (_, index) => <Skeleton key={index} className="h-20 w-full" />)}
        </div>
      ) : (
        <Tabs value={tab} onValueChange={(value) => setTab(value as StatusTab)}>
          <div className="overflow-x-auto rounded-xl border border-border bg-white px-5 pt-3 pb-2 shadow-sm">
            <TabsList aria-label="System status sections" className="flex w-max justify-start gap-6 rounded-none border-none bg-transparent">
              {STATUS_TABS.map((name) => {
                const dot = data.dots[name];
                return (
                  <TabsTrigger key={name} value={name} className={TAB_TRIGGER}>
                    {TAB_LABELS[name]}
                    {dot && (
                      <>
                        <span aria-hidden="true" className={cn("ms-1.5 h-2 w-2 rounded-full border", dot === "critical" ? "border-severity-critical bg-severity-critical" : "border-severity-warning-edge bg-severity-warning")} />
                        <span className="sr-only"> ({dot})</span>
                      </>
                    )}
                  </TabsTrigger>
                );
              })}
            </TabsList>
          </div>
          {STATUS_TABS.map((name) => (
            <TabsContent key={name} value={name} className="mt-4">
              <TabPanel tab={name} data={data} poll={poll} canEditLimits={hasPermission(me, "monitoring.limits")}
                seesCosts={hasPermission(me, "servers.costs")} />
            </TabsContent>
          ))}
        </Tabs>
      )}
    </section>
  );
}
