import { Plus } from "lucide-react";
import { Link } from "react-router";

import { Button } from "@/components/ui/button";
import { QueryError } from "@/components/ui/query-error";
import { StatusBadge } from "@/components/ui/status-badge";
import { Day } from "@/components/ui/day";
import { Mono } from "@/pages/designV2/Board";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { type ClientDetail, useGetClientRunningQuery, useGetServersQuery } from "../fleetApi";
import { Card, NotAvailable, Row } from "./parts";

const NO_FILTER = { status: "", provider: "", assigned: "", search: "", archived: "" };

/** The Platform tab: this client's servers, the release recorded on each, and the domain. Read only here; Create server is on the Servers page. */
export function PlatformTab({ client }: { client: ClientDetail }) {
  const tx = useBoardText();
  const servers = useGetServersQuery({ ...NO_FILTER, client: client.id, page: 1, page_size: 50 });
  const running = useGetClientRunningQuery(client.id);
  const rows = servers.currentData?.results ?? [];
  const releaseOf = (id: string) => running.currentData?.results.find((entry) => entry.server.id === id)?.release?.tag;
  const head = (label: string) => <div className="text-[12px] font-medium text-t3 ar:text-[12.5px]">{label}</div>;
  const COLS = "grid grid-cols-[minmax(0,1.4fr)_110px_minmax(0,1.3fr)_90px] gap-x-4";
  return (
    <div className="flex flex-col gap-5">
      <Card title={tx("Servers")} action={
        <Button variant="secondary" size="compact" asChild>
          <Link to="/servers"><Plus aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("Create server")}</Link>
        </Button>
      }>
        {servers.error ? (
          <QueryError title={tx("The servers could not be loaded")} error={servers.error} retry={() => servers.refetch()} />
        ) : rows.length === 0 ? (
          <NotAvailable>{servers.isLoading ? "…" : tx("No server yet")}</NotAvailable>
        ) : (
          <div className="rounded-xl border border-line px-1.5 pt-1.5">
            <div className={`${COLS} border-b border-line px-4 py-2.5`}>{head(tx("Server"))}{head(tx("Status"))}{head(tx("Plan"))}{head(tx("Version"))}</div>
            {rows.map((row) => (
              <div key={row.id} className={`${COLS} h-12 items-center rounded-[10px] px-4`}>
                <Mono className="text-[12.5px] font-medium text-t1">{row.label}</Mono>
                <div><StatusBadge tone={row.status === "ready" ? "ok" : "neutral"} dot>{row.status}</StatusBadge></div>
                <span className="text-[12.5px] text-t3">{[row.plan, row.region].filter(Boolean).join(" · ")}</span>
                <div>{releaseOf(row.id) ? <Mono className="text-[12px] text-t3">{releaseOf(row.id)}</Mono> : <span className="text-t3">—</span>}</div>
              </div>
            ))}
          </div>
        )}
      </Card>
      <Card title={tx("Domain and deploy")}>
        <div className="flex flex-col">
          <Row first label={tx("Production domain")}>{client.domain ? <Mono className="text-[12px] text-t3">{client.domain}</Mono> : <StatusBadge>{tx("Not set")}</StatusBadge>}</Row>
          <Row label={tx("Certificate")}><NotAvailable>{tx("Not available yet")}</NotAvailable></Row>
          <Row label={tx("Last deploy")}>{running.currentData?.results[0]?.recorded_at ? <span className="text-[12px] text-t3"><Day value={running.currentData.results[0].recorded_at} /></span> : <NotAvailable>{tx("Not available yet")}</NotAvailable>}</Row>
        </div>
      </Card>
    </div>
  );
}
