import { Plus } from "lucide-react";
import { Link } from "react-router";

import { deployReaders, serverReaders } from "@/components/layout/navigation";
import { Button } from "@/components/ui/button";
import { QueryError } from "@/components/ui/query-error";
import { StatusBadge, type BadgeTone } from "@/components/ui/status-badge";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { useGetClientDeploymentsQuery } from "@/features/deployments/deploymentsApi";
import { STATE_INFO } from "@/features/deployments/codes";
import { useGetServerStatusQuery } from "@/features/status/statusApi";
import { HEALTH_TEXT, healthOf, useClientHealth } from "./hubData";
import { formatInstantDayIn } from "@/lib/datetime";
import { useT } from "@/i18n";
import { Mono } from "@/pages/designV2/Board";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { type ClientDetail, useGetClientRunningQuery, useGetServersQuery } from "../fleetApi";
import { SERVER_STATUS_LABELS, labelOf } from "../labels";
import { Card, NotAvailable, Row } from "./parts";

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
  return <StatusBadge tone={tone} dot>{`${Math.max(0, Math.floor(row.number))} ${tx("days left")}`}</StatusBadge>;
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
    <span className="inline-flex items-center gap-2">
      <span className="text-[12px] text-t3">{formatInstantDayIn(ran.finished_at ?? ran.started_at, language)}</span>
      <Mono className="text-[12px] text-t3">{ran.tag}</Mono>
      {info && info.tone === "bad" && <StatusBadge tone="bad" dot>{tx("Failed")}</StatusBadge>}
    </span>
  );
}

const NO_FILTER = { status: "", provider: "", assigned: "", search: "", archived: "" };

/** The Platform tab: this client's servers, the release recorded on each, and the domain. Read only here; Create server is on the Servers page. */
export function PlatformTab({ client }: { client: ClientDetail }) {
  const tx = useBoardText();
  const { language } = useT();
  const me = useMe();
  const readsDeploys = deployReaders.some((key) => hasPermission(me, key));
  const servers = useGetServersQuery({ ...NO_FILTER, client: client.id, page: 1, page_size: 50 });
  const running = useGetClientRunningQuery(client.id);
  const rows = servers.currentData?.results ?? [];
  // the certificate is the one the client's address is served on: its first server in service (any first one when none is)
  const certServer = rows.find((row) => row.status === "ready") ?? rows[0];
  const readsStatus = serverReaders.some((key) => hasPermission(me, key));
  const releaseOf = (id: string) => running.currentData?.results.find((entry) => entry.server.id === id)?.release?.tag;
  const head = (label: string) => <div className="text-[12px] font-medium leading-4 text-t3 ar:text-[12.5px]">{label}</div>;
  const health = useClientHealth(client.id);
  const COLS = "grid grid-cols-[minmax(0,1.5fr)_100px_110px_112px_minmax(0,1.3fr)_70px_40px] gap-x-4";
  return (
    <div className="flex flex-col gap-5">
      <Card title={tx("Servers")} action={
        <Button variant="secondary" size="compact" asChild>
          <Link to="/servers"><Plus aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("Create server")}</Link>
        </Button>
      }>
        {rows.length === 0 ? (
          <NotAvailable>{servers.isLoading ? "…" : tx("No server yet")}</NotAvailable>
        ) : (
          <div className="rounded-xl border border-line px-1.5 pt-1.5">
            <div className={`${COLS} border-b border-line px-4 py-2.5`}>{head(tx("Server"))}{head(tx("Provider"))}{head(tx("Health"))}{head(tx("Status"))}{head(tx("Plan"))}{head(tx("Version"))}<span /></div>
            {rows.map((row) => (
              <div key={row.id} className={`${COLS} h-12 items-center rounded-[10px] px-4`}>
                <Mono className="text-[12.5px] font-medium text-t1">{row.label}</Mono>
                <span className="truncate text-[12.5px] capitalize text-t2">{row.provider}</span>
                {(() => { const state = healthOf(health.rows?.find((entry) => entry.id === row.id)?.state); return state ? <div className="flex items-center gap-[7px] text-[12.5px] text-t2"><span className={state === "ok" ? "size-[7px] rounded-full bg-success" : "size-[7px] rounded-full bg-warning"} />{tx(HEALTH_TEXT[state])}</div> : <span className="text-t3">—</span>; })()}
                <div><StatusBadge tone={row.status === "ready" ? "ok" : "neutral"} dot>{tx(labelOf(SERVER_STATUS_LABELS, row.status))}</StatusBadge></div>
                <span className="text-[12.5px] text-t3">{[row.plan, row.region].filter(Boolean).join(" · ")}</span>
                <div>{releaseOf(row.id) ? <Mono className="text-[12px] text-t3">{releaseOf(row.id)}</Mono> : <span className="text-t3">—</span>}</div>
                <span />
              </div>
            ))}
            {rows.length < 2 && <div className="flex h-[53px] items-center gap-3 border-t border-dashed border-line-panel px-4"><span className="text-[13px] text-t3">{tx("Production · not created yet")}</span></div>}
          </div>
        )}
      </Card>
      <Card title={tx("Domain and deploy")}>
        <div className="flex flex-col">
          <Row first label={tx("Production domain")}>{client.domain ? <Mono className="text-[12px] text-t3">{client.domain}</Mono> : <StatusBadge>{tx("Not set")}</StatusBadge>}</Row>
          <Row label={tx("Certificate")}>{readsStatus && certServer ? <CertificateRow serverId={certServer.id} /> : <NotAvailable>{servers.isLoading ? "…" : tx("No server yet")}</NotAvailable>}</Row>
          <Row label={tx("Last deploy")}>
            {readsDeploys ? <LastDeployRow clientId={client.id} fallback={running.currentData?.results[0]?.recorded_at ?? undefined} />
              : running.currentData?.results[0]?.recorded_at ? <span className="text-[12px] text-t3">{formatInstantDayIn(running.currentData.results[0].recorded_at, language)}</span>
              : <NotAvailable>{running.isLoading ? "…" : tx("No deploy yet")}</NotAvailable>}
          </Row>
        </div>
      </Card>
    </div>
  );
}
