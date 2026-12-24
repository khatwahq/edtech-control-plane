import { Bell, Landmark, Pencil, Server, TriangleAlert, Users, type LucideIcon } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { TextControl } from "@/components/ui/form-field";
import { QueryError } from "@/components/ui/query-error";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { Spinner } from "@/components/ui/spinner";
import { type AuditEvent, cursorOf, useAuditEventsQuery } from "@/features/audit/auditApi";
import { useT } from "@/i18n";
import { cairoDayOf, cairoToday, formatClock, formatExact, formatInstantDayShortIn, formatRelativeDay } from "@/lib/datetime";
import { cn } from "@/lib/utils";
import { useBoardText } from "@/pages/designV2/useBoardText";

import type { ClientDetail } from "../fleetApi";
import { activityText } from "./activityText";

const PAGE_SIZE = "25";
const noop = () => undefined;

/**
 * The board's filter row. The audit API filters by one exact action key, actor, outcome and time, not by area or text, so
 * the area chips and the search stay in place as the board draws them, disabled, with the tooltip "Soon".
 */
function FilterRow() {
  const tx = useBoardText();
  return (
    <div className="flex items-center gap-2" title={tx("Soon")}>
      <fieldset disabled className="m-0 min-w-0 border-0 p-0">
        <SegmentedControl size="sm" className="[&>button]:h-[22px]" label={tx("Filter")} value="all" onValueChange={noop}
          options={[{ value: "all", label: tx("All") }, { value: "money", label: tx("Money") }, { value: "platform", label: tx("Platform") }, { value: "people", label: tx("People") }]} />
      </fieldset>
      <span className="ms-auto"><TextControl className="w-[260px]" disabled aria-label={tx("Search activity")} placeholder={tx("Search activity")} /></span>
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
 * The Changes view (board "Activity"): this client's audit events in words, newest first, grouped Today, Yesterday and
 * Earlier. The audit API is the source (target = this client); it has no area or text filter, so the board's filter
 * chips and search are not shown. "Load more" follows the API's cursor.
 */
export function ChangesView({ client }: { client: ClientDetail }) {
  return (
    <div className="flex flex-col gap-6">
      <FilterRow />
      <ChangesList client={client} />
    </div>
  );
}

function ChangesList({ client }: { client: ClientDetail }) {
  const tx = useBoardText();
  const { language } = useT();
  const [cursor, setCursor] = useState("");
  const [earlier, setEarlier] = useState<AuditEvent[]>([]);
  const audit = useAuditEventsQuery({ actor: "", action: "", target_type: "", target_id: client.id, outcome: "", since: "", until: "", cursor, page_size: PAGE_SIZE });
  const events = [...earlier, ...(audit.currentData?.results ?? [])];
  const next = cursorOf(audit.currentData?.next ?? null);
  const today = cairoToday();

  if (audit.error && events.length === 0) return <QueryError title={tx("Activity could not be loaded")} error={audit.error} retry={audit.refetch} />;
  if (!audit.currentData && events.length === 0) return <div className="flex justify-center py-10"><Spinner /></div>;
  if (events.length === 0) {
    return <div className="rounded-xl border border-dashed border-line px-4 py-10 text-center text-[13px] text-t3 ar:text-[13.5px]">{tx("Nothing has changed for this client yet.")}</div>;
  }
  return (
    <div className="flex flex-col gap-6">
      {GROUPS.map(({ id, title }) => {
        const rows = events.filter((event) => groupOf(event, today) === id);
        if (rows.length === 0) return null;
        return (
          <div key={id} className="flex flex-col">
            <div className="py-1.5 text-[12px] font-medium leading-4 text-t3 ar:text-[12.5px]">{tx(title)}</div>
            <div className="rounded-xl border border-line px-4">
              {rows.map((event, index) => {
                const [Icon, tone] = chipOf(event);
                const who = NOT_A_PERSON[event.actor_label.toLowerCase()];
                return (
                  <div key={event.seq} className={cn("flex min-h-11 items-center gap-3", index > 0 && "min-h-[45px] border-t border-line")}>
                    <span className={cn("flex size-8 shrink-0 items-center justify-center rounded-[9px]", TONE[tone][0])}><Icon aria-hidden="true" strokeWidth={1.75} className={cn("size-3.5", TONE[tone][1])} /></span>
                    <div className="flex min-w-0 flex-col gap-0.5">
                      <span className="text-[13.5px] font-medium text-t1">{activityText(event, language)}</span>
                      <span className="truncate text-[12px] text-t3">{who ? tx(who) : event.actor_label}</span>
                    </div>
                    <span className="ms-auto flex items-center gap-2.5">
                      <time dateTime={event.created_at} title={formatExact(event.created_at)} className="whitespace-nowrap font-mono text-[11.5px] tabular-nums text-t3 ar:font-sans">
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
