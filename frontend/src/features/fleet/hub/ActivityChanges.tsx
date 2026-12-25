import { Bell, Landmark, Pencil, Server, TriangleAlert, Users, type LucideIcon } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { TextControl } from "@/components/ui/form-field";
import { QueryError } from "@/components/ui/query-error";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { Spinner } from "@/components/ui/spinner";
import { type AuditEvent, cursorOf, useAuditEventsQuery } from "@/features/audit/auditApi";
import { paymentReaders, serverReaders } from "@/components/layout/navigation";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { useGetClientPaymentsQuery } from "@/features/finance/financeApi";
import { useT } from "@/i18n";
import { cairoDayOf, cairoToday, formatClock, formatExact, formatInstantDayShortIn, formatRelativeDay } from "@/lib/datetime";
import { cn } from "@/lib/utils";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { type ClientDetail, useGetServersQuery } from "../fleetApi";
import { type Area, activityText, areaOf } from "./activityText";
import { useActivityAccess } from "./activityAccess";

const PAGE_SIZE = "25";

type AreaFilter = "all" | Area;

/**
 * The board's filter row. The audit API has no area or text filter, so the chips and the search work here over the events
 * already loaded: the area by the action key's prefix, the search as a substring of the line as shown.
 */
function FilterRow({ area, onArea, query, onQuery }: { area: AreaFilter; onArea: (value: AreaFilter) => void; query: string; onQuery: (value: string) => void }) {
  const tx = useBoardText();
  return (
    <div className="flex flex-wrap items-center gap-2">
      <SegmentedControl size="sm" className="[&>button]:h-[22px]" label={tx("Filter")} value={area} onValueChange={(value) => onArea(value as AreaFilter)}
        options={[{ value: "all", label: tx("All") }, { value: "money", label: tx("Money") }, { value: "platform", label: tx("Platform") }, { value: "people", label: tx("People") }]} />
      <span className="ms-auto w-full sm:w-[260px]"><TextControl className="w-full" aria-label={tx("Search activity")} placeholder={tx("Search activity")} value={query} onChange={(event) => onQuery(event.target.value)} /></span>
    </div>
  );
}

const TONE = {
  blue: ["bg-blue-tint", "text-primary-text"],
  warn: ["bg-warn-tint", "text-warn-text"],
  ok: ["bg-ok-tint", "text-ok-text"],
  bad: ["bg-bad-tint", "text-bad"],
  soft: ["bg-soft", "text-t2"],
} as const;

/** The chip of a line: by the area of the action key (the part before the dot); a refused action is red. */
function chipOf(event: Pick<AuditEvent, "action" | "outcome">): [LucideIcon, keyof typeof TONE] {
  if (event.outcome === "refused") return [TriangleAlert, "bad"];
  const area = event.action.split(".")[0] ?? "";
  if (event.action === "finance.invoice_overdue") return [TriangleAlert, "bad"];
  if (area === "finance") return [Landmark, "ok"];
  if (area === "server" || area === "servers" || area === "host" || area === "deployment" || area === "domain") return [Server, "soft"];
  if (area === "alert" || area === "alert_rule" || area === "notification") return [Bell, "warn"];
  if (area === "clients" || area === "client" || area === "onboarding" || area === "crm" || area === "users") return [Users, "soft"];
  return [Pencil, "blue"];
}

/** The people who are not a person: the audit log writes "system", "host" and "anonymous". */
const NOT_A_PERSON: Record<string, string> = { system: "System", host: "Host", anonymous: "Anonymous" };

type Group = "today" | "yesterday" | "earlier";
const GROUPS: { id: Group; title: string }[] = [
  { id: "today", title: "Today · section" },
  { id: "yesterday", title: "Yesterday" },
  { id: "earlier", title: "Earlier" },
];

function groupOf(event: AuditEvent, today: string): Group {
  const when = formatRelativeDay(cairoDayOf(event.created_at), today);
  return when === "today" ? "today" : when === "yesterday" ? "yesterday" : "earlier";
}

/**
 * The Changes view (board "Activity"): the audit events whose target is this client, in words, newest first, grouped Today,
 * Yesterday and Earlier. The audit API filters by one target id, so a client's servers, deployments and invoices (their own
 * targets) are not in it. "Load more" follows the API's cursor.
 */
export function ChangesView({ client }: { client: ClientDetail }) {
  const tx = useBoardText();
  const access = useActivityAccess();
  const [area, setArea] = useState<AreaFilter>("all");
  const [query, setQuery] = useState("");
  return (
    <div className="flex flex-col gap-6">
      <FilterRow area={area} onArea={setArea} query={query} onQuery={setQuery} />
      {access.ownOnly && <div className="-mt-3 text-meta text-t3">{tx("You see only the changes you made.")}</div>}
      <ChangesList client={client} area={area} query={query} />
    </div>
  );
}

function ChangesList({ client, area, query }: { client: ClientDetail; area: AreaFilter; query: string }) {
  const tx = useBoardText();
  const { language } = useT();
  const [cursor, setCursor] = useState("");
  const [earlier, setEarlier] = useState<AuditEvent[]>([]);
  const audit = useAuditEventsQuery({ actor: "", action: "", target_type: "", target_id: client.id, outcome: "", since: "", until: "", cursor, page_size: PAGE_SIZE });
  const events = [...earlier, ...(audit.currentData?.results ?? [])];
  const next = cursorOf(audit.currentData?.next ?? null);
  const today = cairoToday();
  const me = useMe();
  const mayReadPayments = paymentReaders.some((key) => hasPermission(me, key));
  const payments = useGetClientPaymentsQuery(client.id, { skip: !mayReadPayments });
  const mayReadServers = serverReaders.some((key) => hasPermission(me, key));
  const servers = useGetServersQuery({ status: "", provider: "", assigned: "", search: "", archived: "", client: client.id, page: 1, page_size: 50 }, { skip: !mayReadServers });
  const context = { payments: payments.data?.results ?? null, paymentsMore: payments.data?.more ?? true, servers: servers.data?.results ?? null };
  const needle = query.trim().toLowerCase();
  const shown = events.filter((event) => (area === "all" || areaOf(event.action) === area) && (!needle || activityText(event, language, context).toLowerCase().includes(needle)));

  if (audit.error && events.length === 0) return <QueryError title={tx("Activity could not be loaded")} error={audit.error} retry={audit.refetch} />;
  if (!audit.currentData && events.length === 0) return <div className="flex justify-center py-10"><Spinner /></div>;
  if (events.length === 0) {
    return <div className="rounded-xl border border-dashed border-line px-4 py-10 text-center text-[13px] text-t3 ar:text-[13.5px]">{tx("Nothing has changed for this client yet.")}</div>;
  }
  return (
    <div className="flex flex-col gap-6">
      {shown.length === 0 && <div className="rounded-xl border border-dashed border-line px-4 py-10 text-center text-[13px] text-t3 ar:text-[13.5px]">{tx("No loaded change matches.")}</div>}
      {GROUPS.map(({ id, title }) => {
        const rows = shown.filter((event) => groupOf(event, today) === id);
        if (rows.length === 0) return null;
        return (
          <div key={id} className="flex flex-col">
            <div className="py-1.5 text-[12px] font-medium leading-4 text-t3 ar:leading-[15px]">{tx(title)}</div>
            <div className="rounded-xl border border-line px-4">
              {rows.map((event, index) => {
                const [Icon, tone] = chipOf(event);
                const who = NOT_A_PERSON[event.actor_label.toLowerCase()];
                return (
                  <div key={event.seq} className={cn("flex min-h-11 items-center gap-3 py-1", index > 0 && "min-h-[45px] border-t border-line")}>
                    <span className={cn("flex size-8 shrink-0 items-center justify-center rounded-[9px]", TONE[tone][0])}><Icon aria-hidden="true" strokeWidth={1.75} className={cn("size-3.5", TONE[tone][1])} /></span>
                    <div className="flex min-w-0 flex-col gap-0.5">
                      <span className="text-[13.5px] font-medium text-t1 ar:text-[14px]">{activityText(event, language, context)}</span>
                      <span title={who ? undefined : event.actor_label} className="truncate text-[12px] text-t3">{who ? tx(who) : event.actor_name || event.actor_label}</span>
                    </div>
                    <span className="ms-auto flex items-center gap-2.5">
                      <time dateTime={event.created_at} title={formatExact(event.created_at)} className={cn("whitespace-nowrap font-mono text-[11.5px] tabular-nums text-t3", id === "earlier" && "ar:font-sans ar:text-[12.5px]")}>
                        {id === "earlier" ? formatInstantDayShortIn(event.created_at, language) : formatClock(event.created_at)}
                      </time>
                    </span>
                  </div>
                );
              })}
            </div>
          </div>
        );
      })}
      {audit.error && <QueryError title={tx("Activity could not be loaded")} error={audit.error} retry={audit.refetch} />}
      {earlier.length > 0 && !audit.currentData && !audit.error && <div className="flex justify-center"><Spinner /></div>}
      {next && !audit.error && (
        <div className="flex justify-center">
          <Button variant="secondary" onClick={() => { setEarlier(events); setCursor(next); }}>{tx("Load more")}</Button>
        </div>
      )}
    </div>
  );
}
