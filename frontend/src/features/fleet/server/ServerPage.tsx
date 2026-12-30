import { AlertTriangle, ExternalLink, RefreshCw, Server as ServerIcon } from "lucide-react";
import { useMemo, useState } from "react";
import { Link, useParams, useSearchParams } from "react-router";

import { DetailHeader } from "@/components/layout/PageHeader";
import { auditReaders, clientReaders, deployReaders } from "@/components/layout/navigation";
import { Button } from "@/components/ui/button";
import { QueryError } from "@/components/ui/query-error";
import { Skeleton } from "@/components/ui/skeleton";
import { StatusBadge } from "@/components/ui/status-badge";
import { TooltipProvider } from "@/components/ui/tooltip";
import { UnderlineTab, UnderlineTabs, UnderlineTabsList } from "@/components/ui/underline-tabs";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { useT } from "@/i18n";
import { formatInstantDayShortIn } from "@/lib/datetime";
import { Mono } from "@/pages/designV2/Board";
import { useBoardText, useFilledBoardText } from "@/pages/designV2/useBoardText";

import { SoonButton } from "../ClientsBoard";
import { clientPagePath } from "../clientPath";
import { useGetClientChoicesQuery } from "../fleetApi";
import { ServerSheet } from "../ServerSheet";
import { healthOf } from "../serversBoardData";
import { HealthChecks, Identity, Resources } from "./ServerOverview";
import { ActivityTab, BackupsTab, DangerTab, DeploymentsTab, MonitoringTab, SecurityTab } from "./ServerTabs";
import { consoleOf } from "./providerConsole";
import { type ServerPageData, useGetServerPageQuery } from "./serverPageApi";
import { isRecent, lasted } from "./serverWords";

const TABS = ["overview", "deployments", "backups", "monitoring", "security", "activity", "danger"] as const;
type Tab = (typeof TABS)[number];
const TAB_NAMES: Record<Tab, string> = { overview: "Overview", deployments: "Deployments", backups: "Backups", monitoring: "Monitoring", security: "Security & access", activity: "Activity", danger: "Danger zone" };
const REFRESH_MS = 60_000;

const HEALTH_BADGE = {
  running: ["ok", "Running · state"], warning: ["warn", "Warning"], down: ["bad", "Down · state"], maintenance: ["neutral", "Maintenance"], unknown: ["neutral", "Unknown"],
} as const;

/** The header's badge, by the list's own rule, so a server has one word everywhere. */
function stateOf({ server, health, alerts, now }: ServerPageData): readonly ["ok" | "warn" | "bad" | "neutral", string] {
  if (server.archived) return ["neutral", "Archived"];
  if (server.status === "decommissioned") return ["neutral", "Decommissioned"];
  return HEALTH_BADGE[healthOf({ status: server.status, state: server.state, alerts, probe_fresh: isRecent(health.platform.checked_at, now) })];
}

function Down({ data, again, busy }: { data: ServerPageData; again: () => void; busy: boolean }) {
  const tx = useBoardText();
  const fill = useFilledBoardText();
  const { language } = useT();
  const { server, resources } = data;
  const reported = resources.reported_at && lasted((new Date(data.now).getTime() - new Date(resources.reported_at).getTime()) / 1000, language);
  return (
    <div role="alert" className="flex flex-wrap items-start gap-3.5 rounded-lg bg-bad-tint p-4">
      <span aria-hidden="true" className="flex size-8 flex-none items-center justify-center rounded-[9px] text-bad"><AlertTriangle strokeWidth={1.75} className="size-[18px]" /></span>
      <div className="flex min-w-[220px] flex-1 flex-col gap-[5px]">
        <span className="text-[14.5px] font-semibold text-bad">{tx("This server is not answering")}</span>
        <span className="text-[12.5px] leading-[1.65] text-t2">
          {server.client_name ? fill("Students of {client} may not reach their lessons.", { client: server.client_name }) : fill("The platform on {server} did not answer the last check.", { server: server.label })}
          {reported && ` ${fill("The numbers below are from the last report, {time} old.", { time: reported })}`}
        </span>
        <span className="text-[12px] text-t3">{tx("Checking again by itself every minute.")}</span>
      </div>
      <Button type="button" size="compact" disabled={busy} onClick={again}><RefreshCw aria-hidden="true" strokeWidth={1.75} className="size-3" />{tx("Check again")}</Button>
    </div>
  );
}

function Loading() {
  const tx = useBoardText();
  return (
    <div role="status" aria-label={tx("Loading the server…")} className="grid grid-cols-1 gap-6 min-[1180px]:grid-cols-[minmax(0,1fr)_470px]">
      <Skeleton aria-hidden className="h-[420px] rounded-xl" /><Skeleton aria-hidden className="h-[420px] rounded-xl" />
    </div>
  );
}

/**
 * A server's own page, `/servers/<id>` (boards "Server page" and "Server states"): who it is, what it uses, whether it is
 * well, and a tab for each kind of history. It reads what the panel already stores and refreshes every minute. A tab whose
 * endpoint this person may not read is not shown.
 */
export function ServerPage() {
  const { id = "" } = useParams();
  const [params, setParams] = useSearchParams();
  const tx = useBoardText();
  const { language } = useT();
  const me = useMe();
  const fill = useFilledBoardText();
  const [managing, setManaging] = useState(false);
  const page = useGetServerPageQuery(id, { pollingInterval: REFRESH_MS });
  const data = page.currentData;
  const readsClients = clientReaders.some((key) => hasPermission(me, key));
  const choices = useGetClientChoicesQuery(undefined, { skip: !managing }).currentData?.results;
  const clients = useMemo(() => (Array.isArray(choices) ? new Map(choices.map((client) => [client.id, client])) : undefined), [choices]);
  const reads = (keys: string[]) => keys.some((key) => hasPermission(me, key));
  const tabs = TABS.filter((tab) => (tab !== "deployments" || reads(deployReaders)) && (tab !== "activity" || reads(auditReaders)));
  const tab = tabs.find((candidate) => candidate === params.get("tab")) ?? "overview";

  if (page.isError && !data) return <section className="container"><QueryError title={tx("This server could not be loaded")} error={page.error} retry={page.refetch} /></section>;
  const server = data?.server;
  const providerConsole = consoleOf(server?.provider);
  const state = data && stateOf(data);
  const version = data?.health.platform.reported_version ?? server?.installed_release_tag;
  return (
    <TooltipProvider delayDuration={150}>
      <section className="container min-w-0">
        <DetailHeader
          crumbs={[{ label: tx("Servers"), to: "/servers" }, { label: server?.label ?? "…" }]}
          avatar={<ServerIcon aria-hidden="true" strokeWidth={1.75} className="size-[22px]" />}
          title={server ? <span dir="ltr" className="break-words">{server.label}</span> : <Skeleton aria-hidden className="h-7 w-56" />}
          meta={server && state && (
            <>
              {server.client_id && <Link to={clientPagePath(server.client_id)} className="inline-flex items-center gap-1 text-[12.5px] font-medium text-primary-text hover:underline"><span dir="auto">{server.client_name}</span><ExternalLink aria-hidden="true" strokeWidth={1.75} className="size-3" /></Link>}
              {server.client_stage && <StatusBadge>{tx(server.client_stage === "live" ? "Production" : "Staging")}</StatusBadge>}
              <StatusBadge dot tone={state[0]}>{tx(state[1])}</StatusBadge>
              {version && <Mono className="text-[12px] text-t3">{version}</Mono>}
              {/* the date belongs to the recorded release, so it is left out when the server reports another */}
              {version && server.version_since && version === server.installed_release_tag && <><span className="text-t3">·</span><span className="text-[12.5px] text-t3">{tx("since")} {formatInstantDayShortIn(server.version_since, language)}</span></>}
            </>
          )}
          actions={server && (
            <>
              <SoonButton variant="default">{tx("Deploy…")}</SoonButton>
              <SoonButton>{tx("Restart services")}</SoonButton>
              {providerConsole && (
                <Button asChild variant="secondary">
                  <a href={providerConsole.url} target="_blank" rel="noopener noreferrer"><ExternalLink aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{fill("Open in {provider}", { provider: providerConsole.name })}</a>
                </Button>
              )}
            </>
          )}
          tabs={(
            <UnderlineTabs value={tab} onValueChange={(value) => setParams(value === "overview" ? {} : { tab: value }, { replace: true })}>
              <UnderlineTabsList aria-label={tx("Server sections")}>{tabs.map((value) => <UnderlineTab key={value} value={value}>{tx(TAB_NAMES[value])}</UnderlineTab>)}</UnderlineTabsList>
            </UnderlineTabs>
          )}
        />
        <div className="mt-6 flex flex-col gap-6 leading-[normal]">
          {!data ? <Loading /> : (
            <>
              {data.server.state === "down" && !data.server.archived && <Down data={data} again={() => void page.refetch()} busy={page.isFetching} />}
              {tab === "overview" ? (
                <div className="grid grid-cols-1 items-start gap-6 min-[1180px]:grid-cols-[minmax(0,1fr)_470px]">
                  <Identity data={data} action={<Button type="button" variant="secondary" size="compact" onClick={() => setManaging(true)}>{tx("Manage server")}</Button>} />
                  <div className="flex min-w-0 flex-col gap-5"><Resources data={data} /><HealthChecks data={data} /></div>
                </div>
              ) : tab === "deployments" ? <DeploymentsTab key={id} id={id} />
                : tab === "backups" ? <BackupsTab key={id} id={id} />
                  : tab === "monitoring" ? <MonitoringTab key={id} id={id} />
                    : tab === "security" ? <SecurityTab data={data} />
                      : tab === "activity" ? <ActivityTab key={id} id={id} /> : <DangerTab />}
            </>
          )}
        </div>
        {managing && <ServerSheet id={id} clients={clients} readsClients={readsClients} close={() => setManaging(false)} returnFocus={() => undefined} />}
      </section>
    </TooltipProvider>
  );
}
