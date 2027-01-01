import { MessageCircle, Phone } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";

import { Num } from "@/components/ds/Num";
import { Button } from "@/components/ui/button";
import { useT } from "@/i18n";
import { cairoDayOf, cairoToday, formatClock, formatDayShortIn, formatDayTimeIn, formatDaysAgoIn } from "@/lib/datetime";
import { cn } from "@/lib/utils";
import { useBoardText, useFilledBoardText } from "@/pages/designV2/useBoardText";

import type { ContactField, Prospect, SalesGroup, SalesToday, Source, Stage } from "../crmApi";
import { RescheduleDialog } from "../FollowUpActions";
import { LeadStage } from "./LeadCells";
import { leadPath } from "./leadLook";
import type { ShownContact } from "./useShownContacts";

const GROUPS: Record<SalesGroup, { name: string; dot: string; first: number; all: string }> = {
  overdue: { name: "Overdue", dot: "bg-bad", first: 3, all: "/crm/leads?next=overdue" },
  today: { name: "Today · section", dot: "bg-warning", first: 3, all: "/crm/leads?next=today" },
  never_contacted: { name: "Never contacted", dot: "bg-t3", first: 2, all: "/crm/leads?never_contacted=true" },
};

/** When it was due, its time today, or how long the lead has waited for a first call. */
function When({ group, prospect }: { group: SalesGroup; prospect: Prospect }) {
  const tx = useBoardText();
  const { language } = useT();
  const step = prospect.next_follow_up;
  let [text, tone] = ["", "text-t1"];
  if (group === "never_contacted") {
    const fresh = cairoDayOf(prospect.created_at) === cairoToday();
    text = fresh ? formatDayTimeIn(formatClock(prospect.created_at), language) : formatDaysAgoIn(prospect.created_at, new Date(), language);
    tone = fresh ? "text-t2" : "text-warn-text";
  } else if (step) {
    const time = step.due_time ? formatDayTimeIn(step.due_time, language) : "";
    // overdue by some hours: the day is today, so its time says more
    const late = step.due_on === cairoToday() ? time : formatDaysAgoIn(`${step.due_on}T12:00:00Z`, new Date(), language);
    text = group === "today" ? time || tx("Any time") : /^(Yesterday|امبارح)$/.test(late) || step.due_on === cairoToday() ? late : formatDayShortIn(step.due_on, language);
    tone = group === "overdue" ? "text-bad" : "text-t1";
  }
  return <span className={cn("text-[13px] font-semibold", tone)}>{text}</span>;
}

/** What is to be done, then what was said last; a lead never contacted says where it came from. */
function About({ group, prospect, sources }: { group: SalesGroup; prospect: Prospect; sources: Source[] | undefined }) {
  const tx = useBoardText();
  const source = sources?.find(({ slug }) => slug === prospect.source)?.name ?? prospect.source;
  const parts = group === "never_contacted" ? [source && tx(source), prospect.last_action?.text || prospect.subject] : [prospect.next_follow_up?.title, prospect.last_action?.text];
  const [first, second] = parts.filter(Boolean);
  if (!first) return null;
  return (
    <span className="flex min-w-0 flex-1 gap-1 text-[13px] max-sm:basis-full leading-[1.55] text-t2">
      <span dir="auto" title={first} className={cn("truncate", second && "max-w-[70%] flex-none")}>{first}</span>
      {second && <span aria-hidden="true" className="flex-none text-t3">·</span>}
      {second && <span dir="auto" title={second} className="min-w-0 truncate text-t3">{second}</span>}
    </span>
  );
}

export interface TodayRows {
  stages: Stage[] | undefined;
  sources: Source[] | undefined;
  shown: Record<string, ShownContact>;
  works: (prospect: Prospect) => boolean;
  /** The row in focus, by the lead's id. */
  active: string | undefined;
  onFocus: (id: string) => void;
  onShow: (prospect: Prospect, field: ContactField) => void;
  onLog: (prospect: Prospect) => void;
}

function Row({ group, prospect, stages, sources, shown, works, active, onFocus, onShow, onLog }: { group: SalesGroup; prospect: Prospect } & TodayRows) {
  const tx = useBoardText();
  const fill = useFilledBoardText();
  const { name, brand_name, next_follow_up: step } = prospect;
  const contact = shown[prospect.id];
  const on = active === prospect.id;
  return (
    <li data-lead={prospect.id} data-active={on || undefined} onFocus={() => onFocus(prospect.id)}
      className={cn("grid grid-cols-[86px_minmax(0,1fr)_auto] items-center gap-x-3.5 gap-y-2.5 rounded-[10px] border-b border-line px-3.5 py-3 max-lg:grid-cols-[minmax(0,1fr)_auto]", on && "shadow-[inset_0_0_0_2px_var(--color-primary)]")}>
      <span className="max-lg:order-2 max-lg:self-start"><When group={group} prospect={prospect} /></span>
      <div className="flex min-w-0 flex-col gap-[3px] max-lg:order-1">
        <div className="flex min-w-0 flex-wrap items-center gap-x-2 lg:flex-nowrap lg:whitespace-nowrap">
          <Link to={leadPath(prospect)} dir="auto" className="min-w-0 max-w-full truncate text-[13.5px] font-semibold text-t1 hover:underline">{name}</Link>
          {contact?.value
            ? <span className="flex flex-none items-center gap-1.5"><Num className="select-all font-mono text-[12px] text-t1">{contact.value}</Num><span className="text-[11.5px] text-t3">{tx("Logged")}</span></span>
            : brand_name && <span dir="auto" className="min-w-0 max-w-full truncate text-[12px] text-t3">{brand_name}</span>}
        </div>
        <div className="flex min-w-0 items-center gap-x-2 gap-y-1.5 max-sm:flex-wrap"><span className="max-w-[50%] max-sm:max-w-full flex-none"><LeadStage prospect={prospect} stages={stages} /></span><About group={group} prospect={prospect} sources={sources} /></div>
        {contact?.error && <span role="alert" className="text-[11.5px] text-bad">{tx(contact.error)}</span>}
      </div>
      {works(prospect) && (
        <div className="flex flex-wrap gap-1.5 max-lg:order-3 max-lg:col-span-2">
          {prospect.phone_masked && <Button type="button" variant="secondary" size="compact" className="h-7 px-3 max-sm:px-2" aria-label={fill("Show the phone of {name}", { name })} onClick={() => onShow(prospect, "phone")}><Phone aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("Call · control")}</Button>}
          {prospect.has_whatsapp && <Button type="button" variant="secondary" size="compact" className="h-7 px-3 max-sm:px-2" aria-label={fill("Show the WhatsApp number of {name}", { name })} onClick={() => onShow(prospect, "whatsapp")}><MessageCircle aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("WhatsApp")}</Button>}
          <Button type="button" variant={on ? "default" : "secondary"} size="compact" className="h-7 px-3 max-sm:px-2" aria-label={fill("Log an action on {name}", { name })} onClick={() => onLog(prospect)}>{tx("Log action")}</Button>
          {step && <RescheduleDialog key={`${step.id}-${step.version}`} followUp={step} quiet />}
        </div>
      )}
    </li>
  );
}

/** One of the three groups: its first rows, then the rest when asked. Past the 100 the server sends, the list of leads has them. */
export function TodayGroup({ group, rows, ...row }: { group: SalesGroup; rows: SalesToday["groups"][SalesGroup] } & TodayRows) {
  const tx = useBoardText();
  const fill = useFilledBoardText();
  const [open, setOpen] = useState(false);
  const { name, dot, first, all } = GROUPS[group];
  if (!rows.count) return null;
  const shown = open ? rows.results : rows.results.slice(0, first);
  const hidden = rows.results.length - shown.length;
  return (
    <section aria-labelledby={`today-${group}`} className="flex flex-col rounded-xl border border-line p-1.5">
      <div className="flex items-center gap-2 px-3.5 pb-1.5 pt-2.5">
        <span aria-hidden="true" className={cn("size-2 rounded-full", dot)} />
        <h2 id={`today-${group}`} className="m-0 text-[14px] font-semibold text-t1">{tx(name)}</h2>
        <Num className="font-mono text-[11px] font-medium text-t3">{rows.count}</Num>
      </div>
      <ul aria-labelledby={`today-${group}`} className="m-0 list-none p-0">{shown.map((prospect) => <Row key={prospect.id} group={group} prospect={prospect} {...row} />)}</ul>
      {hidden > 0 && <Button type="button" variant="ghost" className="my-1.5 h-auto self-start border-0 px-3.5 py-1.5 text-[12.5px] font-medium text-primary-text hover:bg-transparent hover:underline" onClick={() => setOpen(true)}>{fill("Show {n} more", { n: hidden })}</Button>}
      {!hidden && rows.count > rows.results.length && <Link to={all} className="my-1.5 self-start px-3.5 py-1.5 text-[12.5px] font-medium text-primary-text hover:underline">{tx("See them all in the list of leads")}</Link>}
    </section>
  );
}
