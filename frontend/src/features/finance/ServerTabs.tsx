import { Server as ServerIcon } from "lucide-react";
import { Link } from "react-router";

import { Badge } from "@/components/ui/badge";
import { EmptyState } from "@/components/ui/empty-state";
import { QueryError } from "@/components/ui/query-error";
import { Spinner } from "@/components/ui/spinner";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { RelativeTime } from "@/components/ui/when";
import { useGetClientDeploymentsQuery } from "@/features/deployments/deploymentsApi";
import { DeploymentsTable } from "@/features/deployments/DeploymentsPage";
import { useGetClientRunningQuery } from "@/features/fleet/fleetApi";
import { ATTENTION_TEXT, SERVER_STATUS_LABELS, STAGE_LABELS } from "@/features/fleet/labels";
import { StateBadge } from "@/features/status/parts";
import { type FleetRow, useGetFleetStatusQuery } from "@/features/status/statusApi";
import { useT } from "@/i18n";
import { formatInstantDayIn } from "@/lib/datetime";

import { decimalMinor } from "./format";
import { useFinanceText } from "./text";

const ATTENTION_LABEL = { integrity_alert: "Integrity alert", withdrawn: "Withdrawn" } as const;
const label = (labels: Record<string, string>, value: string | null) => (value ? labels[value] ?? value : "—");
const statusPath = (id: string) => `/fleet/servers/${encodeURIComponent(id)}/status`;

/** The client's servers in service, as the fleet overview reads them (servers.view; the cost only with servers.costs). */
function useClientServers(clientId: string) {
  return useGetFleetStatusQuery({ state: "", client: clientId, provider: "" });
}

/** The monthly cost in whole minor units through format.ts (the API's decimal string, read by string steps only). */
function MonthlyCost({ cost }: { cost: FleetRow["monthly_cost"] }) {
  const { tx, money } = useFinanceText();
  if (!cost) return <span className="text-muted-foreground">{tx("Not recorded")}</span>;
  const minor = decimalMinor(cost.amount, cost.currency);
  return <span className="whitespace-nowrap tabular-nums">{minor === null ? "—" : money(minor, cost.currency)}</span>;
}

function ServerLink({ row }: { row: FleetRow }) {
  return <Link to={statusPath(row.id)} className="font-medium text-primary-text hover:underline">{row.label}</Link>;
}

function NoServers() {
  const { tx } = useFinanceText();
  return <EmptyState icon={ServerIcon} title={tx("No server in service")} description={tx("The client's servers appear here once one is assigned to it.")} />;
}

/**
 * The Servers tab of a client's finance page (PR F7b), read only: the client's servers in service with their stage,
 * status, release, health and last report, as the fleet overview gives them (servers.view, servers.manage or
 * servers.set_host_key). The monthly cost column is there only when the API sends the cost, which it does to a holder
 * of servers.costs alone: the page never hides a cost it was given.
 */
export function ServersTab({ clientId }: { clientId: string }) {
  const { tx } = useFinanceText();
  const fleet = useClientServers(clientId);
  if (fleet.error) return <QueryError title={tx("Could not load this client's servers")} error={fleet.error} retry={fleet.refetch} />;
  if (!fleet.currentData) return <Spinner />;
  const rows = fleet.currentData.results;
  if (!rows.length) return <NoServers />;
  const costs = rows.some((row) => "monthly_cost" in row);
  return (
    <div className="overflow-x-auto">
      <Table aria-label={tx("Servers")}>
        <TableHeader>
          <TableRow>
            <TableHead>{tx("Server")}</TableHead><TableHead>{tx("Stage")}</TableHead><TableHead>{tx("Status")}</TableHead><TableHead>{tx("Release")}</TableHead>
            <TableHead>{tx("Health")}</TableHead><TableHead>{tx("Last report")}</TableHead>
            {costs && <TableHead className="text-end">{tx("Monthly cost")}</TableHead>}
          </TableRow>
        </TableHeader>
        <TableBody>
          {rows.map((row) => (
            <TableRow key={row.id}>
              <TableCell><ServerLink row={row} /><p className="text-xs text-muted-foreground">{row.provider}</p></TableCell>
              <TableCell>{tx(label(STAGE_LABELS, row.stage))}</TableCell>
              <TableCell className="whitespace-nowrap">{tx(label(SERVER_STATUS_LABELS, row.status))}</TableCell>
              <TableCell><span dir="ltr">{row.version ?? tx("Not recorded")}</span></TableCell>
              <TableCell><StateBadge state={row.state} /></TableCell>
              <TableCell className="whitespace-nowrap text-sm">
                <RelativeTime value={row.last_report_at} now={fleet.currentData!.now} />
                {!row.report_fresh && row.last_report_at && <span className="block text-xs text-muted-foreground">{tx("stale")}</span>}
              </TableCell>
              {costs && <TableCell className="text-end"><MonthlyCost cost={row.monthly_cost} /></TableCell>}
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  );
}

/**
 * The Releases tab of a client's finance page (PR F7b), read only: what each of the client's servers runs (a server
 * or release reader: releases.view alone may see it, design/finance.md §8; the API sends each server's label and its
 * release, nothing else), then the client's deploy history with a link to each deployment's page (deploy.uat or
 * deploy.live with a client reader, the API's readers: releases.view gives no right to deployments). Each part is there
 * only for a reader of its API. No deploy starts here.
 */
export function ReleasesTab({ clientId, readsServers, readsRunning, readsDeployments }: {
  clientId: string; readsServers: boolean; readsRunning: boolean; readsDeployments: boolean;
}) {
  return (
    <div className="space-y-6">
      {readsRunning && <Running clientId={clientId} linkServers={readsServers} />}
      {readsDeployments && <History clientId={clientId} />}
    </div>
  );
}

function Running({ clientId, linkServers }: { clientId: string; linkServers: boolean }) {
  const { tx } = useFinanceText();
  const { language } = useT();
  const running = useGetClientRunningQuery(clientId);
  const rows = running.currentData?.results ?? [];
  let body;
  if (running.error) body = <QueryError title={tx("Could not load what the client's servers run")} error={running.error} retry={running.refetch} />;
  else if (!running.currentData) body = <Spinner />;
  else if (!rows.length) body = <NoServers />;
  else {
    body = (
      <div className="overflow-x-auto">
        <Table aria-label={tx("What each server runs")}>
          <TableHeader>
            <TableRow><TableHead>{tx("Server")}</TableHead><TableHead>{tx("Release running")}</TableHead><TableHead>{tx("Recorded")}</TableHead></TableRow>
          </TableHeader>
          <TableBody>
            {rows.map((row) => (
              <TableRow key={row.server.id}>
                <TableCell>
                  {linkServers
                    ? <Link to={statusPath(row.server.id)} className="font-medium text-primary-text hover:underline">{row.server.label}</Link>
                    : <span className="font-medium">{row.server.label}</span>}
                </TableCell>
                <TableCell>
                  <span dir="ltr" className="font-medium">{row.release?.tag ?? tx("Not recorded")}</span>
                  {row.attention && <Badge variant="orange" className="ms-2" title={tx(ATTENTION_TEXT[row.attention])}>{tx(ATTENTION_LABEL[row.attention])}</Badge>}
                </TableCell>
                <TableCell className="whitespace-nowrap text-sm">{formatInstantDayIn(row.recorded_at, language)}</TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
    );
  }
  return (
    <section aria-labelledby="releases-running" className="space-y-3">
      <h3 id="releases-running" className="text-base font-semibold">{tx("What runs now")}</h3>
      {body}
    </section>
  );
}

function History({ clientId }: { clientId: string }) {
  const { tx } = useFinanceText();
  const data = useGetClientDeploymentsQuery(clientId);
  const rows = (data.currentData?.results ?? []).flatMap((job) => job.deployments);
  return (
    <section aria-labelledby="releases-history" className="space-y-3">
      <h3 id="releases-history" className="text-base font-semibold">{tx("Deploy history")}</h3>
      <DeploymentsTable
        compact
        rows={rows}
        loading={!data.currentData && !data.isError}
        fetching={data.isFetching}
        error={data.isError && <QueryError title={tx("Could not load this client's deployments")} error={data.error} retry={data.refetch} />}
      />
    </section>
  );
}
