import { QueryError } from "@/components/ui/query-error";
import { StatusBadge } from "@/components/ui/status-badge";
import { Day } from "@/components/ui/day";
import { auditReaders } from "@/components/layout/navigation";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { useAuditEventsQuery } from "@/features/audit/auditApi";
import { RelativeTime } from "@/components/ui/when";
import { Mono } from "@/pages/designV2/Board";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { type ClientDetail, useGetServersQuery } from "../fleetApi";
import { POLICY_LABELS, STAGE_LABELS, labelOf } from "../labels";
import { Card, NotAvailable, Row, Stat, TextLink } from "./parts";

const NO_FILTER = { status: "", provider: "", assigned: "", search: "", archived: "" };

/** The Overview tab: what exists today. Balance, students, support and the setup step are not in the API yet. */
export function OverviewTab({ client, readsServers }: { client: ClientDetail; readsServers: boolean }) {
  const tx = useBoardText();
  const me = useMe();
  const readsAudit = auditReaders.some((key) => hasPermission(me, key));
  const servers = useGetServersQuery({ ...NO_FILTER, client: client.id, page: 1, page_size: 50 }, { skip: !readsServers });
  const audit = useAuditEventsQuery(
    { actor: "", action: "", target_type: "", target_id: client.id, outcome: "", since: "", until: "", cursor: "", page_size: "5" },
    { skip: !readsAudit },
  );
  const rows = servers.currentData?.results ?? [];
  const live = rows.filter((row) => row.status === "ready" || row.status === "maintenance");
  const events = audit.currentData?.results ?? [];
  const na = <NotAvailable>{tx("Not available yet")}</NotAvailable>;

  return (
    <div className="grid grid-cols-1 items-start gap-6 lg:grid-cols-[minmax(0,1fr)_340px]">
      <div className="flex min-w-0 flex-col gap-5">
        <div className="flex flex-wrap gap-x-7 border-y border-line">
          <Stat label={tx("Balance")} value="—" sub={tx("Not available yet")} />
          <Stat label={tx("Platform")} value={readsServers ? <Mono className="font-sans">{`${live.length} / ${rows.length}`}</Mono> : "—"}
            sub={readsServers ? `${tx("servers")}${client.pinned_release_tag ? ` · ${client.pinned_release_tag}` : ""}` : tx("Not available yet")} />
          <Stat label={tx("Students")} value="—" sub={tx("Not available yet")} />
          <Stat label={tx("Support")} value="—" sub={tx("Not available yet")} />
        </div>
        {readsServers && (
          <Card title={tx("Platform")} action={<TextLink to={`/clients/${encodeURIComponent(client.id)}?tab=platform`}>{tx("Open Platform tab")}</TextLink>}>
            {servers.error ? (
              <QueryError title={tx("The servers could not be loaded")} error={servers.error} retry={() => servers.refetch()} />
            ) : rows.length === 0 ? (
              <NotAvailable>{servers.isLoading ? "…" : tx("No server yet")}</NotAvailable>
            ) : (
              <div className="-mt-1.5 flex flex-col">
                {rows.map((row, index) => (
                  <div key={row.id} className={`flex min-h-11 items-center gap-3 ${index ? "border-t border-line" : "border-t border-line"}`}>
                    <Mono className="text-[12.5px] font-medium text-t1">{row.label}</Mono>
                    <StatusBadge tone={row.status === "ready" ? "ok" : "neutral"} dot>{row.status}</StatusBadge>
                    <span className="ms-auto text-[12.5px] text-t3">{[row.plan, row.region].filter(Boolean).join(" · ")}</span>
                  </div>
                ))}
              </div>
            )}
          </Card>
        )}
        {readsAudit && (
          <Card title={tx("Recent activity")} action={<TextLink to={`/audit?target_id=${encodeURIComponent(client.id)}`}>{tx("See all")}</TextLink>}>
            {audit.error ? (
              <QueryError title={tx("The activity could not be loaded")} error={audit.error} retry={() => audit.refetch()} />
            ) : events.length === 0 ? (
              <NotAvailable>{audit.isLoading ? "…" : tx("Nothing yet")}</NotAvailable>
            ) : (
              <div className="-mt-1.5 flex flex-col">
                {events.map((event, index) => (
                  <div key={event.seq} className={`flex min-h-[38px] items-center gap-3.5 ${index ? "border-t border-line" : ""}`}>
                    <span className="w-24 flex-none text-[11.5px] text-t3"><RelativeTime value={event.created_at} now={new Date()} /></span>
                    <span className="min-w-0 truncate text-[13px] text-t2">{event.action}</span>
                  </div>
                ))}
              </div>
            )}
          </Card>
        )}
      </div>
      <div className="flex min-w-0 flex-col gap-5">
        <Card title={tx("Details")}>
          <div className="flex flex-col">
            <Row first label={tx("Stage")}><StatusBadge tone="blue" dot>{labelOf(STAGE_LABELS, client.stage)}</StatusBadge></Row>
            <Row label={tx("Domain")}>{client.domain ? <Mono className="text-[12px] text-t3">{client.domain}</Mono> : na}</Row>
            <Row label={tx("Support")}><span className="text-[13px] text-t2">{labelOf(POLICY_LABELS, client.support_policy)}</span></Row>
            <Row label={tx("Support until")}><span className="text-[13px] text-t2"><Day value={client.support_until} /></span></Row>
            <Row label={tx("Client since")}><span className="text-[12.5px] text-t3"><Day value={client.created_at} /></span></Row>
          </div>
        </Card>
        <Card title={tx("People")}>
          {client.contacts.length === 0 ? <NotAvailable>{tx("No contacts yet")}</NotAvailable> : client.contacts.map((contact) => (
            <div key={contact.id} className="flex items-center gap-2.5">
              <span className="flex size-[26px] items-center justify-center rounded-full bg-track text-[10.5px] font-semibold text-t2">{contact.name.slice(0, 1).toUpperCase()}</span>
              <div className="flex flex-col"><span className="text-[13.5px] text-t1">{contact.name}</span><span className="text-[12px] text-t3">{contact.role_label}</span></div>
            </div>
          ))}
        </Card>
      </div>
    </div>
  );
}
