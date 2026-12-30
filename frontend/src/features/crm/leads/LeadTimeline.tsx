import { ArrowRight, Eraser, Eye, type LucideIcon, MessageCircle, Pencil, Phone, Plus, RotateCcw, Tag, UserCog, Users, X } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { StatusBadge } from "@/components/ui/status-badge";
import { ClientsError, StatusTabs } from "@/features/fleet/ClientsBoard";
import { useT } from "@/i18n";
import { describeApiError } from "@/lib/api/errorMessages";
import { cairoDayOf, formatClock, formatDayIn, formatDayTimeIn } from "@/lib/datetime";
import { cn } from "@/lib/utils";
import { useBoardText, useFilledBoardText } from "@/pages/designV2/useBoardText";

import { ACTIVITY_KIND_TEXT, LOGGED_KINDS, textOf } from "../codes";
import { type Activity, type Stage, useGetTimelineQuery } from "../crmApi";
import { LeadCard } from "./LeadCards";
import { actionLook, stageLook } from "./leadLook";

const ICON: Record<string, LucideIcon> = {
  call: Phone, whatsapp: MessageCircle, meeting: Users, demo: Users, note: Pencil,
  created: Plus, stage_changed: Tag, assigned: UserCog, lost: X, reopened: RotateCcw, converted: ArrowRight, erased: Eraser, revealed: Eye,
};
const FILTERS = [{ value: "", name: "All" }, { value: "call", name: "Calls" }, { value: "whatsapp", name: "WhatsApp" }, { value: "meeting", name: "Meetings" }, { value: "note", name: "Notes" }];

/** "Stage: New → Contacted", or the owner before and after: what a recorded change did. */
function Change({ activity, stages }: { activity: Activity; stages: Stage[] | undefined }) {
  const tx = useBoardText();
  const stageOf = (slug: string) => { const stage = stages?.find((one) => one.slug === slug); return { key: slug, name: tx(stage?.name ?? slug), ...stageLook(stage) }; };
  const owner = (name: string | null) => ({ key: name ?? "", name: name ?? tx("Unassigned"), tone: "neutral" as const, dot: false });
  const isOwner = activity.kind === "assigned";
  const steps = isOwner ? [owner(activity.previous_assignee_name), owner(activity.assignee_name)] : [activity.from_stage, activity.to_stage].filter(Boolean).map(stageOf);
  if (!steps.length) return null;
  return (
    <div className="flex flex-wrap items-center gap-2 text-[11.5px] text-t3">
      <span>{tx(isOwner ? "Owner · section" : "Stage")}</span>
      {steps.map(({ key, name, tone }, index) => (
        <span key={`${key}${index}`} className="flex min-w-0 items-center gap-2">{index > 0 && <ArrowRight aria-hidden="true" strokeWidth={1.75} className="size-3 flex-none rtl:rotate-180" />}<StatusBadge tone={tone} className="max-w-full"><span dir="auto" className="truncate">{name}</span></StatusBadge></span>
      ))}
    </div>
  );
}

function Entry({ activity, stages }: { activity: Activity; stages: Stage[] | undefined }) {
  const tx = useBoardText();
  const fill = useFilledBoardText();
  const { language } = useT();
  const person = (LOGGED_KINDS as readonly string[]).includes(activity.kind);
  const Icon = ICON[activity.kind] ?? Tag;
  const name = activity.kind === "revealed" ? (activity.outcome === "email" ? "Email shown" : "Number shown") : activity.kind === "call" ? "Call · state" : textOf(ACTIVITY_KIND_TEXT, activity.kind);
  const result = person && activity.outcome ? actionLook(activity) : null;
  return (
    <article data-system={!person || undefined} className="flex items-start gap-3">
      <span aria-hidden="true" className={cn("flex size-8 flex-none items-center justify-center rounded-[9px]", person ? "bg-blue-tint text-primary-text" : "bg-soft text-t2")}><Icon strokeWidth={1.75} className="size-[15px]" /></span>
      <div className="flex min-w-0 flex-1 flex-col gap-[5px]">
        <div className="flex min-h-5 flex-wrap items-center gap-x-2 gap-y-1 text-[12px] text-t3">
          <h4 className="m-0 text-[13px] font-semibold text-t1">{tx(name)}</h4>
          {result && <StatusBadge tone={result.tone}>{tx(result.text === "Held" ? "Held · control" : result.text)}</StatusBadge>}
          <span dir="auto">{activity.author_name ?? tx("The system")}</span>
          {activity.duration_minutes ? <span>{fill("{n} min", { n: activity.duration_minutes })}</span> : null}
          <time dateTime={activity.occurred_at} className="ms-auto whitespace-nowrap">{formatDayTimeIn(formatClock(activity.occurred_at), language)}</time>
        </div>
        {person && activity.body && <p dir="auto" className="m-0 w-fit max-w-full whitespace-pre-line break-words text-start text-[13.5px] leading-[1.7] text-t1">{activity.body}</p>}
        {!person && activity.kind !== "revealed" && <Change activity={activity} stages={stages} />}
      </div>
    </article>
  );
}

/** One page of the story (50 rows), under a line for each day; a day that began on the page before has its line there. */
function Page({ prospectId, kind, page, stages, onMore }: { prospectId: string; kind: string; page: number; stages: Stage[] | undefined; onMore?: () => void }) {
  const tx = useBoardText();
  const { language } = useT();
  const asked = { prospectId, kind: kind || undefined };
  const query = useGetTimelineQuery({ ...asked, page });
  const before = useGetTimelineQuery({ ...asked, page: page - 1 }, { skip: page === 1 }).currentData?.results.at(-1);
  if (query.isError) return <ClientsError title={tx("Could not load the timeline")} detail={tx(describeApiError(query.error))} retry={() => void query.refetch()} />;
  const rows = query.currentData?.results;
  if (!rows) return <Spinner />;
  if (page === 1 && !rows.length) return <p className="m-0 text-[13px] text-t3">{tx(kind ? "Nothing of this kind yet." : "Nothing logged yet.")}</p>;
  return (
    <>
      {rows.map((activity, index) => {
        const day = cairoDayOf(activity.occurred_at);
        const last = index ? rows[index - 1] : before;
        return (
          <div key={activity.id} className="contents">
            {day !== (last && cairoDayOf(last.occurred_at)) && <h3 className="m-0 flex items-center gap-2.5 pt-1.5 text-[12px] font-semibold text-t3 after:h-px after:flex-1 after:bg-line">{formatDayIn(day, language)}</h3>}
            <Entry activity={activity} stages={stages} />
          </div>
        );
      })}
      {query.currentData?.next && onMore && <Button type="button" variant="secondary" size="compact" className="self-start" onClick={onMore}>{tx("Show the older ones")}</Button>}
    </>
  );
}

/** Everything that happened with the lead, newest first: what people logged, and what was recorded for them. */
export function LeadTimeline({ prospectId, stages }: { prospectId: string; stages: Stage[] | undefined }) {
  const tx = useBoardText();
  const [kind, setKind] = useState("");
  const [pages, setPages] = useState(1);
  return (
    <LeadCard title={tx("Timeline · section")} end={(
      <div className="max-w-full overflow-x-auto [scrollbar-width:none]"><StatusTabs label={tx("Show in the timeline")} value={kind} onChange={(next) => { setKind(next); setPages(1); }} tabs={FILTERS.map(({ value, name }) => ({ value, name: tx(name), count: undefined }))} /></div>
    )}>
      {Array.from({ length: pages }, (_, index) => (
        <Page key={`${kind}${index}`} prospectId={prospectId} kind={kind} page={index + 1} stages={stages} onMore={index + 1 === pages ? () => setPages(pages + 1) : undefined} />
      ))}
    </LeadCard>
  );
}
