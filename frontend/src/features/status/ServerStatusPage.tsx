import { ChevronRight, RefreshCw } from "lucide-react";
import { useState } from "react";
import { Link, useParams } from "react-router";

import { useAppDispatch } from "@/app/hooks";
import { deployReaders } from "@/components/layout/navigation";
import { Button } from "@/components/ui/button";
import { QueryError } from "@/components/ui/query-error";
import { SelectField } from "@/components/ui/select-field";
import { Skeleton } from "@/components/ui/skeleton";
import { UnderlineTab, UnderlineTabs, UnderlineTabsContent, UnderlineTabsList } from "@/components/ui/underline-tabs";
import { RelativeTime } from "@/components/ui/when";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { api } from "@/lib/api/api";
import { cn } from "@/lib/utils";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { REFRESH_OPTIONS, STAGE_TEXT, TAB_LABELS, worstSeverity } from "./format";
import { StateBadge, WorstBadge } from "./parts";
import { STATUS_TABS, type StatusTab, useGetServerStatusQuery } from "./statusApi";
import { TabPanel } from "./tabs";

/**
 * A server's system status (design/observability.md §7.2): the reachability state and the worst open alert in the
 * header, as two separate badges, with the last check, stage and auto-refresh; eleven tabs with a dot where something is
 * wrong; value rows with their source and limits, 24 h / 7 d / 30 d charts and the tables. Read with a server reader's
 * permission; nothing here downloads or copies data, and no business number appears (those are O5's).
 */
export function ServerStatusPage() {
  const tx = useBoardText();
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
    <section className="container flex min-w-0 flex-col gap-5">
      <nav aria-label={tx("Breadcrumb")} className="flex items-center gap-1.5 text-[13px] text-t3">
        <Link to="/servers" className="hover:text-primary-text hover:underline">{tx("Servers")}</Link>
        <ChevronRight aria-hidden="true" strokeWidth={1.75} className="size-3.5 rtl:rotate-180" />
        <span dir="auto" className="text-t2">{data?.server.label ?? tx("Server")}</span>
      </nav>

      <header className="flex flex-wrap items-end justify-between gap-4">
        <div className="flex min-w-0 flex-col gap-2.5">
          <h1 className="m-0 text-[28px] font-semibold leading-[1.3] text-t1 en:tracking-[-0.03em] ar:text-[26px]">{tx("System status")}</h1>
          {data && (
            <p className="m-0 text-[13.5px] leading-[1.6] text-t3">
              <span dir="auto" className="font-medium text-t1">{data.server.label}</span>
              {" · "}{data.server.client_name ? <span dir="auto">{data.server.client_name}</span> : tx("no client")}
              {" · "}{tx("last check")} <RelativeTime value={data.last_check} now={data.now} />
              {" · "}{tx("stage:")} <span className="font-medium text-t1">{data.server.stage ? tx(STAGE_TEXT[data.server.stage] ?? data.server.stage) : "—"}</span>
              {data.server.archived && ` · ${tx("archived · state")}`}
            </p>
          )}
          {/* Two facts, side by side: whether the server answers (the six states of §4) and its worst open alert. */}
          <dl className="m-0 flex flex-wrap items-center gap-x-5 gap-y-2 text-[13px]">
            <div className="flex items-center gap-2">
              <dt className="text-t3">{tx("Reachability")}</dt>
              <dd className="m-0">{data ? <StateBadge state={data.state} /> : <Skeleton className="h-5 w-20" />}</dd>
            </div>
            <div className="flex items-center gap-2">
              <dt className="text-t3">{tx("Worst open alert")}</dt>
              <dd className="m-0">
                {!data ? <Skeleton className="h-5 w-20" /> : worst ? <WorstBadge severity={worst} /> : <span className="text-t2">{tx("None · state")}</span>}
              </dd>
            </div>
          </dl>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <Button asChild variant="secondary"><Link to={`/servers?server=${encodeURIComponent(id)}`}>{tx("Server details")}</Link></Button>
          <span className="text-[13px] text-t3">{tx("Auto-refresh")}</span>
          <SelectField aria-label={tx("Auto-refresh")} value={refresh} onValueChange={setRefresh} options={REFRESH_OPTIONS.map((option) => ({ ...option, label: tx(option.label) }))} className="w-28" />
          <Button type="button" variant="secondary" onClick={refreshNow} disabled={status.isFetching}>
            <RefreshCw aria-hidden="true" strokeWidth={1.75} className={cn("size-3.5", status.isFetching && "animate-spin motion-reduce:animate-none")} />
            {tx("Refresh")}
          </Button>
        </div>
      </header>

      {status.isError ? (
        <QueryError title={tx("Could not load the system status")} error={status.error} retry={status.refetch} />
      ) : !data ? (
        <div role="status" aria-label={tx("Loading the system status")} className="flex flex-col gap-3">
          <Skeleton className="h-10 w-full" />
          {Array.from({ length: 4 }, (_, index) => <Skeleton key={index} className="h-20 w-full" />)}
        </div>
      ) : (
        <UnderlineTabs value={tab} onValueChange={(value) => setTab(value as StatusTab)}>
          <UnderlineTabsList aria-label={tx("System status sections")} className="relative">
            {STATUS_TABS.map((name) => {
              const dot = data.dots[name];
              return (
                <UnderlineTab key={name} value={name}>
                  {tx(`${TAB_LABELS[name]} · section`)}
                  {dot && (
                    <>
                      <span aria-hidden="true" className={cn("size-1.5 rounded-full", dot === "critical" ? "bg-bad" : "bg-warning")} />
                      <span className="sr-only"> ({tx(`${dot} · state`)})</span>
                    </>
                  )}
                </UnderlineTab>
              );
            })}
          </UnderlineTabsList>
          {STATUS_TABS.map((name) => (
            <UnderlineTabsContent key={name} value={name} className="mt-5 focus-visible:outline-none">
              <TabPanel tab={name} data={data} poll={poll} canEditLimits={hasPermission(me, "monitoring.limits")}
                seesCosts={hasPermission(me, "servers.costs")} seesDeployments={deployReaders.some((key) => hasPermission(me, key))} />
            </UnderlineTabsContent>
          ))}
        </UnderlineTabs>
      )}
    </section>
  );
}
