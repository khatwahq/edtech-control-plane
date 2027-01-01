import { Plus } from "lucide-react";
import { Link } from "react-router";

import { Button } from "@/components/ui/button";
import { StatusBadge } from "@/components/ui/status-badge";
import { QueryError } from "@/components/ui/query-error";
import { auditReaders, financeReaders } from "@/components/layout/navigation";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { useAuditEventsQuery } from "@/features/audit/auditApi";
import { useGetClientPlanQuery } from "@/features/finance/financeApi";
import { formatExact, formatFeedTimeIn, formatInstantDayIn } from "@/lib/datetime";
import { Mono } from "@/pages/designV2/Board";
import { useT } from "@/i18n";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { ClientEditor } from "../ClientForm";
import { type ClientDetail, useGetServersQuery } from "../fleetApi";
import { SERVER_STATUS_LABELS, STAGE_LABELS, labelOf } from "../labels";
import { activityText } from "./activityText";
import { HEALTH_TEXT, ROLE_BOARD_TEXT, healthOf, initialsOf, ownerOf, useClientHealth } from "./hubData";
import { BalanceStat, NextStepBanner, StudentsStat, SupportStat } from "./OverviewData";
import { inForce, shareText } from "./money";
import { Card, Cut, NotAvailable, PackageBadge, Row, Stat, StatStrip, TextLink } from "./parts";
import { LiveSince } from "./RecordGoLive";
import { SupportCard } from "./SupportCard";

/** A package the panel knows by name shows its Arabic label; any other keeps the name as stored. */
const KNOWN_PACKAGES: Record<string, string> = { "lifetime deal": "Lifetime deal", lifetime: "Lifetime deal" };
function packageLabel(name: string, tx: (en: string) => string): string {
  const key = name.trim().toLowerCase();
  return Object.hasOwn(KNOWN_PACKAGES, key) ? tx(KNOWN_PACKAGES[key]!) : name;
}

const NO_FILTER = { status: "", provider: "", assigned: "", search: "", archived: "" };

/**
 * The Overview tab, on real data wherever an endpoint exists: the step card (onboarding checks), Balance and Revenue share
 * (contract and payments), Platform (servers and their monitoring), Students (business numbers). Support has no source
 * yet and stays "Not available yet". Each part reads only what its own permission allows and says so when it fails.
 */
export function OverviewTab({ client, readsServers }: { client: ClientDetail; readsServers: boolean }) {
  const tx = useBoardText();
  const { language } = useT();
  const me = useMe();
  const readsAudit = auditReaders.some((key) => hasPermission(me, key));
  const servers = useGetServersQuery({ ...NO_FILTER, client: client.id, page: 1, page_size: 50 }, { skip: !readsServers });
  const audit = useAuditEventsQuery(
    { actor: "", action: "", target_type: "", target_id: client.id, outcome: "", since: "", until: "", cursor: "", page_size: "5" },
    { skip: !readsAudit },
  );
  const health = useClientHealth(client.id);
  const canCreate = hasPermission(me, "servers.manage") && client.status !== "archived"; // as the Platform tab offers it
  const readsPlan = financeReaders.some((key) => hasPermission(me, key));
  const plan = useGetClientPlanQuery(client.id, { skip: !readsPlan });
  const version = inForce(plan.currentData?.results);
  const packageName = version?.plan || undefined;
  const noPlan = <span className="text-[12.5px] text-t3">{plan.isError ? tx("Could not load") : "—"}</span>;
  const share = version ? shareText(version, language) : null;
  const rows = servers.currentData?.results ?? [];
  const live = rows.filter((row) => row.status === "ready" || row.status === "maintenance");
  const events = audit.currentData?.results ?? [];
  const owner = ownerOf(client.contacts);

  return (
    <div className="grid grid-cols-1 items-start gap-6 min-[1360px]:grid-cols-[minmax(0,1fr)_340px]">
      <div className="flex min-w-0 flex-col gap-5">
        <NextStepBanner clientId={client.id} />
        <StatStrip>
          <BalanceStat clientId={client.id} />
          <Stat label={tx("Platform")}
            value={!readsServers || servers.isError ? "—" : servers.currentData ? <Mono className="font-sans">{`${live.length} / ${rows.length}`}</Mono> : "…"}
            sub={!readsServers ? tx("Not available for your role") : servers.isError ? <QueryError compact title={tx("Could not load")} error={servers.error} retry={servers.refetch} />
              : `${tx("servers")}${client.pinned_release_tag ? ` · ${client.pinned_release_tag}` : ""}`} />
          <StudentsStat clientId={client.id} />
          <SupportStat />
        </StatStrip>
        <Card title={tx("Platform")} action={readsServers ? <TextLink to={`/clients/${encodeURIComponent(client.id)}?tab=platform`}>{tx("Open Platform tab")}</TextLink> : undefined}>
          {!readsServers ? (
            <NotAvailable>{tx("Not available for your role")}</NotAvailable>
          ) : servers.isError ? (
            <QueryError title={tx("Could not load")} error={servers.error} retry={servers.refetch} />
          ) : servers.isLoading ? (
            <NotAvailable>…</NotAvailable>
          ) : (
            <div className="-mt-1.5 flex flex-col">
              {rows.map((row) => {
                const state = healthOf(health.rows?.find((entry) => entry.id === row.id)?.state);
                return (
                  <div key={row.id} className="flex min-h-[45px] flex-wrap items-center gap-x-3 border-t border-line py-1">
                    <span className={row.status === "ready" ? "size-[7px] flex-none rounded-full bg-success" : "box-border size-[7px] flex-none rounded-full border-[1.5px] border-t3"} />
                    <Cut className="text-[12.5px] font-medium text-t1">{row.label}</Cut>
                    <StatusBadge>{tx(labelOf(SERVER_STATUS_LABELS, row.status))}</StatusBadge>
                    {state && <span className="text-[12.5px] text-t3">{tx(HEALTH_TEXT[state])}</span>}
                    <span className="ms-auto text-[12.5px] text-t3">{[row.plan, row.region].filter(Boolean).join(" · ")}</span>
                  </div>
                );
              })}
              {/* the board's empty slot: no second server yet, with the Create server button in place. A client
                  that went live has its production on the server it has, so nothing is missing there */}
              {rows.length < 2 && !(client.stage === "live" && rows.length > 0) && (
                <div className="flex min-h-[51px] items-center gap-3 border-t border-line">
                  <span className="box-border size-[7px] flex-none rounded-full border-[1.5px] border-t3" />
                  <span className="text-[13px] text-t3">{tx("Production · not created")}</span>
                  {canCreate && (
                    <span className="ms-auto">
                      <Button variant="secondary" size="compact" asChild>
                        <Link to="/servers"><Plus aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("Create server")}</Link>
                      </Button>
                    </span>
                  )}
                </div>
              )}
            </div>
          )}
        </Card>
        <Card title={tx("Recent activity")} action={readsAudit ? <TextLink to={`/audit?target_id=${encodeURIComponent(client.id)}`}>{tx("See all")}</TextLink> : undefined}>
            {!readsAudit ? (
              <NotAvailable>{tx("Not available for your role")}</NotAvailable>
            ) : audit.isError ? (
              <QueryError title={tx("Could not load")} error={audit.error} retry={audit.refetch} />
            ) : events.length === 0 ? (
              <NotAvailable>{audit.isLoading ? "…" : tx("Nothing yet")}</NotAvailable>
            ) : (
              <div className="-mt-1.5 flex flex-col">
                {events.map((event) => (
                  <div key={event.seq} className={`flex min-h-[39px] items-center gap-3.5 border-t border-line`}>
                    <span className="font-mono text-[11.5px] text-t3"><time dateTime={event.created_at} title={formatExact(event.created_at)}>{formatFeedTimeIn(event.created_at, new Date(), language)}</time></span>
                    <span title={activityText(event, language, { servers: rows })} className="min-w-0 truncate text-[13px] text-t2">{activityText(event, language, { servers: rows })}</span>
                  </div>
                ))}
              </div>
            )}
        </Card>
      </div>
      <div className="grid min-w-0 grid-cols-1 items-start gap-5 min-[900px]:grid-cols-2 min-[1360px]:grid-cols-1">
        <Card title={tx("Details")} action={hasPermission(me, "clients.manage") && client.status !== "archived" && <ClientEditor client={client} />}>
          <div className="flex flex-col">
            <Row first label={tx("Stage")}><StatusBadge tone="blue" dot>{tx(labelOf(STAGE_LABELS, client.stage))}</StatusBadge></Row>
            {client.stage === "live" && <LiveSince client={client} />}
            <Row label={tx("Package")}>{packageName ? <PackageBadge>{packageLabel(packageName, tx)}</PackageBadge> : noPlan}</Row>
            <Row label={tx("Domain")}>{client.domain ? <Cut className="text-[12px] text-t3">{client.domain}</Cut> : <span className="text-[12.5px] text-t3">—</span>}</Row>
            <Row label={tx("Owner")}>{owner ? <span className="break-words text-[13.5px] text-t1">{owner.name}</span> : <span className="text-[12.5px] text-t3">—</span>}</Row>
            {/* the group's join link is a credential: selectable text, never a link */}
            <Row label={tx("WhatsApp")}>{client.support_whatsapp_url ? <Cut className="text-[12px] text-t3 select-all">{client.support_whatsapp_url}</Cut> : <span className="text-[12.5px] text-t3">—</span>}</Row>
            <Row label={tx("Client since")}><span className="text-[12.5px] text-t3">{formatInstantDayIn(client.created_at, language)}</span></Row>
            {/* the owner-approved extra row: the board has four KPI cards, so the contract's commission is shown here */}
            <Row label={tx("Revenue share")}>{share ? <bdi dir="ltr" className="text-[12.5px] text-t3">{share}</bdi> : noPlan}</Row>
          </div>
        </Card>
        <SupportCard client={client} />
        <Card title={tx("People")}>
          {client.contacts.length === 0 ? <NotAvailable>{tx("No contacts yet")}</NotAvailable> : client.contacts.map((contact) => (
            <div key={contact.id} className="flex items-center gap-2.5">
              <span className="flex size-[26px] items-center justify-center rounded-full bg-track text-[10.5px] font-semibold text-t2">{initialsOf(contact.name)}</span>
              <div className="flex flex-col"><span className="text-[13.5px] text-t1">{contact.name}</span><span className="text-[12px] text-t3">{Object.hasOwn(ROLE_BOARD_TEXT, contact.role_label) ? tx(ROLE_BOARD_TEXT[contact.role_label]!) : contact.role_label}</span></div>
            </div>
          ))}
        </Card>
      </div>
    </div>
  );
}
