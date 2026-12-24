import { StatusBadge } from "@/components/ui/status-badge";
import { QueryError } from "@/components/ui/query-error";
import { auditReaders, financeReaders } from "@/components/layout/navigation";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { useAuditEventsQuery } from "@/features/audit/auditApi";
import { useGetClientPlanQuery } from "@/features/finance/financeApi";
import { formatExact, formatFeedTimeIn, formatInstantDayIn, formatDayIn } from "@/lib/datetime";
import { Mono } from "@/pages/designV2/Board";
import { useT } from "@/i18n";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { type ClientDetail, useGetServersQuery } from "../fleetApi";
import { POLICY_LABELS, SERVER_STATUS_LABELS, STAGE_LABELS, labelOf } from "../labels";
import { activityText } from "./activityText";
import { HEALTH_TEXT, ROLE_BOARD_TEXT, healthOf, initialsOf, ownerOf, useClientHealth } from "./hubData";
import { BalanceStat, NextStepBanner, RevenueShareStat, StudentsStat } from "./OverviewData";
import { Card, NotAvailable, Row, Stat, TextLink } from "./parts";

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
  const readsPlan = financeReaders.some((key) => hasPermission(me, key));
  const plan = useGetClientPlanQuery(client.id, { skip: !readsPlan });
  const packageName = plan.currentData?.results.find((version) => version.in_force)?.package;
  const rows = servers.currentData?.results ?? [];
  const live = rows.filter((row) => row.status === "ready" || row.status === "maintenance");
  const events = audit.currentData?.results ?? [];
  const owner = ownerOf(client.contacts);
  const na = <NotAvailable>{tx("Not available yet")}</NotAvailable>;

  return (
    <div className="grid grid-cols-1 items-start gap-6 lg:grid-cols-[minmax(0,1fr)_340px]">
      <div className="flex min-w-0 flex-col gap-5">
        <NextStepBanner clientId={client.id} />
        <div className="flex flex-wrap gap-x-5 border-y border-line [&>*:not(:first-child)]:border-s [&>*:not(:first-child)]:border-line [&>*:not(:first-child)]:ps-5">
          <BalanceStat clientId={client.id} />
          <RevenueShareStat clientId={client.id} />
          {readsServers && (
            <Stat label={tx("Platform")}
              value={servers.isError ? "—" : servers.currentData ? <Mono className="font-sans">{`${live.length} / ${rows.length}`}</Mono> : "…"}
              sub={servers.isError ? <QueryError compact title={tx("Could not load")} error={servers.error} retry={servers.refetch} />
                : `${tx("servers")}${client.pinned_release_tag ? ` · ${client.pinned_release_tag}` : ""}`} />
          )}
          <StudentsStat clientId={client.id} />
          <Stat label={tx("Support")} value="—" sub={tx("Not available yet")} />
        </div>
        {readsServers && (
          <Card title={tx("Platform")} action={<TextLink to={`/clients/${encodeURIComponent(client.id)}?tab=platform`}>{tx("Open Platform tab")}</TextLink>}>
            {servers.isError ? (
              <QueryError title={tx("Could not load")} error={servers.error} retry={servers.refetch} />
            ) : rows.length === 0 ? (
              <NotAvailable>{servers.isLoading ? "…" : tx("No server yet")}</NotAvailable>
            ) : (
              <div className="-mt-1.5 flex flex-col">
                {rows.map((row, index) => {
                  const state = healthOf(health.rows?.find((entry) => entry.id === row.id)?.state);
                  return (
                  <div key={row.id} className={`flex min-h-11 items-center gap-3 ${index ? "border-t border-line" : "border-t border-line"}`}>
                    <Mono className="text-[12.5px] font-medium text-t1">{row.label}</Mono>
                    <StatusBadge tone={row.status === "ready" ? "ok" : "neutral"} dot>{tx(labelOf(SERVER_STATUS_LABELS, row.status))}</StatusBadge>
                    {state && <span className="text-[12.5px] text-t3">{tx(HEALTH_TEXT[state])}</span>}
                    <span className="ms-auto text-[12.5px] text-t3">{[row.plan, row.region].filter(Boolean).join(" · ")}</span>
                  </div>
                  );
                })}
              </div>
            )}
          </Card>
        )}
        {readsAudit && (
          <Card title={tx("Recent activity")} action={<TextLink to={`/audit?target_id=${encodeURIComponent(client.id)}`}>{tx("See all")}</TextLink>}>
            {audit.isError ? (
              <QueryError title={tx("Could not load")} error={audit.error} retry={audit.refetch} />
            ) : events.length === 0 ? (
              <NotAvailable>{audit.isLoading ? "…" : tx("Nothing yet")}</NotAvailable>
            ) : (
              <div className="-mt-1.5 flex flex-col">
                {events.map((event, index) => (
                  <div key={event.seq} className={`flex min-h-[38px] items-center gap-3.5 ${index ? "border-t border-line" : ""}`}>
                    <span className="font-mono text-[11.5px] text-t3"><time dateTime={event.created_at} title={formatExact(event.created_at)}>{formatFeedTimeIn(event.created_at, new Date(), language)}</time></span>
                    <span className="min-w-0 truncate text-[13px] text-t2">{activityText(event, language)}</span>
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
            {packageName && <Row label={tx("Package")}><StatusBadge>{packageName}</StatusBadge></Row>}
            <Row label={tx("Domain")}>{client.domain ? <Mono className="text-[12px] text-t3">{client.domain}</Mono> : na}</Row>
            <Row label={tx("Owner")}>{owner ? <span className="text-[13.5px] text-t1">{owner.name}</span> : <span className="text-[12.5px] text-t3">{tx("Not set")}</span>}</Row>
            {/* the group's join link is a credential: selectable text, never a link */}
            <Row label={tx("WhatsApp")}>{client.support_whatsapp_url ? <Mono className="whitespace-normal break-all text-[12px] text-t3 select-all">{client.support_whatsapp_url}</Mono> : <span className="text-[12.5px] text-t3">{tx("Not set")}</span>}</Row>
            <Row label={tx("Client since")}><span className="text-[12.5px] text-t3">{formatInstantDayIn(client.created_at, language)}</span></Row>
            <Row label={tx("Support")}><span className="text-[13px] text-t2">{tx(labelOf(POLICY_LABELS, client.support_policy))}</span></Row>
            <Row label={tx("Support until")}><span className="text-[13px] text-t2">{client.support_until ? formatDayIn(client.support_until, language) : "—"}</span></Row>
          </div>
        </Card>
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
