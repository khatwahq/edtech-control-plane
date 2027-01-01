import { Plus } from "lucide-react";
import type { ReactNode } from "react";

import { deployReaders, serverReaders } from "@/components/layout/navigation";
import { Button } from "@/components/ui/button";
import { QueryError } from "@/components/ui/query-error";
import { StatusBadge, type BadgeTone } from "@/components/ui/status-badge";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { ClientDeployments } from "@/features/deployments/ClientDeployments";
import { useGetClientDeploymentsQuery } from "@/features/deployments/deploymentsApi";
import { STATE_INFO } from "@/features/deployments/codes";
import { useGetServerStatusQuery } from "@/features/status/statusApi";
import { VideoLibraryCard } from "@/features/video/VideoLibraryCard";
import { HEALTH_TEXT, healthOf, useClientHealth } from "./hubData";
import { cn } from "@/lib/utils";
import { cairoDayOf, cairoToday, formatClock, formatInstantDayIn, formatInstantDayShortIn } from "@/lib/datetime";
import { useT } from "@/i18n";
import { Mono } from "@/pages/designV2/Board";
import { useBoardText, useFilledBoardText } from "@/pages/designV2/useBoardText";

import { type ClientDetail, useGetClientRunningQuery, useGetServersQuery } from "../fleetApi";
import { SERVER_STATUS_LABELS, labelOf } from "../labels";
import { PinSection } from "../ReleaseLinks";
import { ServerEditor } from "../ServerForm";
import { DataVideoCard } from "./DataVideoCard";
import { Card, Cut, NotAvailable, Row, TextLink } from "./parts";

/** The TLS certificate of a server, from the certificate monitor's row of its status (the probe checks it every few hours). */
function CertificateRow({ serverId }: { serverId: string }) {
  const tx = useBoardText();
  const status = useGetServerStatusQuery(serverId);
  if (status.isError) return <QueryError compact title={tx("Could not load")} error={status.error} retry={status.refetch} />;
  if (!status.currentData) return <NotAvailable>…</NotAvailable>;
  const row = status.currentData.tabs.overview.find((entry) => entry.key === "tls");
  if (!row || row.checked_at === null) return <NotAvailable>{tx("Not checked yet")}</NotAvailable>;
  if (row.number === null) return <StatusBadge tone="warn" dot>{tx("Could not be read")}</StatusBadge>;
  const tone: BadgeTone = row.badge === "critical" ? "bad" : row.badge === "warning" ? "warn" : "ok";
  const days = Math.max(0, Math.floor(row.number));
  return <StatusBadge tone={tone} dot>{tone === "ok" ? tx("Valid") : `${days} ${tx("days left")}`}</StatusBadge>;
}

/** The newest deployment of the client that has run (deploy.uat or deploy.live); one that never started is not a deploy yet. */
function LastDeployRow({ clientId, fallback }: { clientId: string; fallback: string | undefined }) {
  const tx = useBoardText();
  const { language } = useT();
  const deployments = useGetClientDeploymentsQuery(clientId);
  if (deployments.isError) return <QueryError compact title={tx("Could not load")} error={deployments.error} retry={deployments.refetch} />;
  if (!deployments.currentData) return <NotAvailable>…</NotAvailable>;
  const ran = deployments.currentData.results.flatMap((job) => job.deployments).filter((row) => row.started_at !== null)
    .sort((a, b) => (b.started_at ?? "").localeCompare(a.started_at ?? ""))[0];
  if (!ran) return fallback ? <span className="text-[12px] text-t3">{formatInstantDayIn(fallback, language)}</span> : <NotAvailable>{tx("No deploy yet")}</NotAvailable>;
  const info = STATE_INFO[ran.state];
  return (
    <span className="flex flex-wrap items-center gap-x-2 gap-y-1 py-1">
      {/* the version reads left to right, the date in the page's own direction */}
      <span className="font-mono text-[12px] tabular-nums text-t3 ar:font-sans"><Mono className="whitespace-normal">{ran.tag}</Mono>{` · ${whenText(ran.finished_at ?? ran.started_at!, language)}`}</span>
      {info && info.tone === "bad" && <StatusBadge tone="bad" dot>{tx("Failed")}</StatusBadge>}
    </span>
  );
}

/** "yesterday 16:40" (Arabic «امبارح 16:40»): the day in words for today and yesterday, the short date for older ones, then the Cairo clock. */
function whenText(value: string, language: "en" | "ar"): string {
  const gap = Math.round((Date.parse(`${cairoToday()}T00:00:00Z`) - Date.parse(`${cairoDayOf(value)}T00:00:00Z`)) / 86_400_000);
  const day = gap === 0 ? (language === "ar" ? "النهارده" : "today") : gap === 1 ? (language === "ar" ? "امبارح" : "yesterday") : formatInstantDayShortIn(value, language);
  return `${day} ${formatClock(value)}`;
}

const NO_FILTER = { status: "", provider: "", assigned: "", search: "", archived: "" };

/** What the board calls Environment: the client's stage decides it until a server carries its own (UAT is Staging, Live is Production). */
const ENVIRONMENT: Record<string, string> = { uat: "Staging", live: "Production" };

/** The Platform tab (board): the servers, the domain and last deploy, and the data and video card. They need a server reader. */
function ServersAndDomain({ client }: { client: ClientDetail }) {
  const tx = useBoardText();
  const fill = useFilledBoardText();
  const { language } = useT();
  const me = useMe();
  const readsDeploys = deployReaders.some((key) => hasPermission(me, key));
  const canCreate = hasPermission(me, "servers.manage");
  const servers = useGetServersQuery({ ...NO_FILTER, client: client.id, page: 1, page_size: 50 });
  const running = useGetClientRunningQuery(client.id);
  const rows = servers.currentData?.results ?? [];
  // the certificate is the one the client's address is served on: its first server in service (any first one when none is)
  const certServer = rows.find((row) => row.status === "ready") ?? rows[0];
  const readsStatus = serverReaders.some((key) => hasPermission(me, key));
  const releaseOf = (id: string) => running.currentData?.results.find((entry) => entry.server.id === id)?.release?.tag;
  const head = (label: string) => <div className="text-[12px] font-medium leading-4 text-t3 ar:text-[12.5px]">{label}</div>;
  const health = useClientHealth(client.id);
  // a server carries no environment of its own: with two of them the stage cannot say which is which
  const environment = rows.length > 1 ? undefined : ENVIRONMENT[client.stage];
  const stagingServer = client.stage === "uat" && rows.length === 1 ? rows[0] : undefined;
  const total = servers.currentData?.count ?? 0;
  // on a phone each server is a card: its name, then each value under its own heading
  const COLS = "grid grid-cols-[minmax(0,1.5fr)_100px_110px_112px_minmax(0,1.3fr)_70px_40px] gap-x-4 max-[640px]:grid-cols-2 max-[640px]:gap-y-3";
  const cell = (label: string, value: ReactNode, wide = false) => (
    <div className={cn("min-w-0", wide && "max-[640px]:order-last max-[640px]:col-span-2")}><div className="mb-1 hidden max-[640px]:block">{head(label)}</div>{value}</div>
  );
  /** What stands where a server would: never "No server yet" for a list that did not load. */
  const noServer = servers.isError ? <QueryError compact title={tx("Could not load")} error={servers.error} retry={servers.refetch} />
    : <NotAvailable>{servers.isLoading ? "…" : tx("No server yet")}</NotAvailable>;
  return (
    <>
      <Card title={tx("Servers")} action={canCreate && client.status !== "archived" ? (
        <ServerEditor clientId={client.id} clientName={client.name} trigger={
          <Button variant="secondary" size="compact"><Plus aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("Create server")}</Button>
        } />
      ) : undefined}>
        {rows.length === 0 ? noServer : (
          <div className="overflow-x-auto rounded-xl border border-line px-1.5 pt-1.5"><div className="min-w-[800px] max-[640px]:min-w-0">
            <div className={`${COLS} border-b border-line px-4 py-2.5 max-[640px]:hidden`}>{head(tx("Server"))}{head(tx("Environment"))}{head(tx("Health · section"))}{head(tx("Status · section"))}{head(tx("Plan"))}{head(tx("Version"))}<span /></div>
            {rows.map((row) => (
              <div key={row.id} className={`${COLS} h-12 items-center rounded-lg px-4 max-[640px]:h-auto max-[640px]:items-start max-[640px]:rounded-none max-[640px]:border-line max-[640px]:px-3 max-[640px]:py-3.5 max-[640px]:[&:nth-child(n+3)]:border-t`}>
                <div className="min-w-0 max-[640px]:col-span-2"><Cut className="text-[12.5px] font-medium text-t1">{row.label}</Cut></div>
                {cell(tx("Environment"), environment ? <StatusBadge>{tx(environment)}</StatusBadge> : <span className="text-t3">—</span>)}
                {cell(tx("Health · section"), (() => { const state = healthOf(health.rows?.find((entry) => entry.id === row.id)?.state); return state ? <div className="flex items-center gap-[7px] text-[12.5px] text-t2"><span className={state === "ok" ? "size-[7px] rounded-full bg-success" : "size-[7px] rounded-full bg-warning"} />{tx(HEALTH_TEXT[state])}</div> : <span className="text-t3">—</span>; })())}
                {cell(tx("Status · section"), <StatusBadge tone={row.status === "ready" ? "ok" : "neutral"} dot>{tx(labelOf(SERVER_STATUS_LABELS, row.status))}</StatusBadge>)}
                {cell(tx("Plan"), <span className="line-clamp-2 min-w-0 text-[12.5px] text-t3">{[row.plan, row.vcpu ? `${row.vcpu} vCPU` : "", row.ram_mb ? `${Math.round(row.ram_mb / 1024)} GB` : ""].filter(Boolean).join(" · ") || "—"}</span>, true)}
                {cell(tx("Version"), releaseOf(row.id) ? <Mono className="text-[12px] text-t3">{releaseOf(row.id)}</Mono> : <span className="text-t3">—</span>)}
                <span className="max-[640px]:hidden" />
              </div>
            ))}
            {/* a live client's one server is its production one */}
            {rows.length < 2 && client.stage !== "live" && <div className="flex h-[53px] items-center gap-3 border-t border-dashed border-line-panel px-4"><span className="text-[13px] text-t3">{tx("Production · not created yet")}</span></div>}
          </div></div>
        )}
        {/* the API gives one page: a longer list is never cut without a word */}
        {total > rows.length && rows.length > 0 && <p className="m-0 text-[12.5px] text-t3">{fill("Showing {shown} of this client's {all} servers.", { shown: rows.length, all: total })}</p>}
      </Card>
      <Card title={tx("Domain and deploy")} action={readsDeploys ? <TextLink to="/deployments">{tx("Deployments")}</TextLink> : undefined}>
        <div className="flex flex-col">
          <Row first label={tx("Staging address")}>{stagingServer?.address ? <Cut className="text-[12px] text-t3">{stagingServer.address}</Cut> : <NotAvailable>{servers.isLoading ? "…" : servers.isError ? tx("Could not load") : "—"}</NotAvailable>}</Row>
          <Row label={tx("Production domain")}>{client.domain ? <Cut className="text-[12px] text-t3">{client.domain}</Cut> : <StatusBadge>{tx("Not set")}</StatusBadge>}</Row>
          <Row label={tx("Certificate")}>{readsStatus && certServer ? <CertificateRow serverId={certServer.id} /> : readsStatus ? noServer : <NotAvailable>{tx("Not available for your role")}</NotAvailable>}</Row>
          <Row label={tx("Last deploy")}>
            {readsDeploys ? <LastDeployRow clientId={client.id} fallback={running.currentData?.results[0]?.recorded_at ?? undefined} />
              : running.currentData?.results[0]?.recorded_at ? <span className="text-[12px] text-t3">{formatInstantDayIn(running.currentData.results[0].recorded_at, language)}</span>
              : running.isError ? <QueryError compact title={tx("Could not load")} error={running.error} retry={running.refetch} />
              : <NotAvailable>{running.isLoading ? "…" : tx("No deploy yet")}</NotAvailable>}
          </Row>
        </div>
      </Card>
      <DataVideoCard clientId={client.id} serverId={readsStatus ? certServer?.id : undefined} />
    </>
  );
}

const BOX = "rounded-xl border border-line p-[18px]";

/**
 * The Platform tab: what the board draws, then the release the client is held at and its own deployments, with Deploy.
 * Someone who only reads the video library sees that card and nothing else (`readsRelease` false).
 */
export function PlatformTab({ client, readsServers, readsRelease }: { client: ClientDetail; readsServers: boolean; readsRelease: boolean }) {
  const me = useMe();
  return (
    <div className="flex flex-col gap-5">
      {readsServers && <ServersAndDomain client={client} />}
      <VideoLibraryCard client={client} />
      {readsRelease && <div className={`${BOX} [&>section]:border-t-0 [&>section]:pt-0`}><PinSection client={client} canManage={hasPermission(me, "clients.manage")} /></div>}
      {deployReaders.some((key) => hasPermission(me, key)) && <div className={BOX}><ClientDeployments client={client} /></div>}
    </div>
  );
}
