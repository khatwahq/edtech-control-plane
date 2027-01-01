import { ArrowDown, ArrowRight, MessageCircle, Pencil, Phone, Tag, Users } from "lucide-react";
import { Fragment } from "react";
import { Link } from "react-router";

import { Num } from "@/components/ds/Num";
import { Skeleton } from "@/components/ui/skeleton";
import { StatusBadge } from "@/components/ui/status-badge";
import { useT } from "@/i18n";
import { cairoDayOf, cairoToday, formatClock, formatDayIn, formatDayTimeIn } from "@/lib/datetime";
import { useNarrow } from "@/lib/useNarrow";
import { cn } from "@/lib/utils";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { ACTIVITY_KIND_TEXT, textOf } from "../codes";
import type { Feed, FeedRow, Stage } from "../crmApi";
import { FEED_KINDS, feedPeriod } from "./feedViews";
import { actionLook, leadPath, stageLook } from "./leadLook";

const COLS = "grid grid-cols-[66px_108px_minmax(0,1fr)_92px_104px_minmax(0,1.7fr)_214px] items-center gap-x-3 px-3.5";
const HEADS = ["Who", "Lead · section", "Kind", "Result", "What was said", "Stage change"];
const ICON = { call: Phone, whatsapp: MessageCircle, meeting: Users, demo: Users, note: Pencil } as const;
const DASH = <span className="text-[12px] text-t3">—</span>;

function Time({ row }: { row: FeedRow }) {
  const { language } = useT();
  return <time dateTime={row.occurred_at} className="whitespace-nowrap text-[12.5px] text-t2">{formatDayTimeIn(formatClock(row.occurred_at), language)}</time>;
}

function LeadOf({ row: { prospect } }: { row: FeedRow }) {
  return (
    <span className="flex min-w-0 flex-col items-start">
      <Link to={leadPath(prospect)} dir="auto" className="max-w-full truncate text-[13px] font-semibold leading-[1.55] text-t1 hover:underline">{prospect.name}</Link>
      {prospect.brand_name && <span dir="auto" className="max-w-full truncate text-[11.5px] leading-[1.55] text-t3">{prospect.brand_name}</span>}
    </span>
  );
}

function KindOf({ row }: { row: FeedRow }) {
  const tx = useBoardText();
  const Icon = ICON[row.kind as keyof typeof ICON] ?? Tag;
  return <span className="flex min-w-0 items-center gap-1.5 whitespace-nowrap text-[12.5px] text-t2"><Icon aria-hidden="true" strokeWidth={1.75} className="size-3.5 flex-none text-t3" />{tx(FEED_KINDS.find(({ value }) => value === row.kind)?.name ?? textOf(ACTIVITY_KIND_TEXT, row.kind))}</span>;
}

function ResultOf({ row }: { row: FeedRow }) {
  const tx = useBoardText();
  if (row.kind === "stage_changed") return DASH;
  const { text, tone } = actionLook(row);
  return <span className="flex min-w-0"><StatusBadge tone={tone}>{tx(text === "Held" ? "Held · control" : text)}</StatusBadge></span>;
}

/** The stage before and after, when the action moved the lead. */
function MoveOf({ row, stages }: { row: FeedRow; stages: Stage[] | undefined }) {
  const tx = useBoardText();
  const steps = [row.from_stage, row.to_stage].filter(Boolean);
  if (!row.to_stage) return DASH;
  return (
    <span className="flex min-w-0 items-center gap-2">
      {steps.map((slug, index) => {
        const stage = stages?.find((one) => one.slug === slug);
        const { tone, dot } = stageLook(stage);
        return (
          <Fragment key={`${slug}${index}`}>
            {index > 0 && <ArrowRight aria-hidden="true" strokeWidth={1.75} className="size-3 flex-none text-t3 rtl:rotate-180" />}
            <StatusBadge tone={tone} dot={dot && index === steps.length - 1} className="min-w-0"><span dir="auto" className="truncate">{tx(stage?.name ?? slug)}</span></StatusBadge>
          </Fragment>
        );
      })}
    </span>
  );
}

function Said({ row, wrap }: { row: FeedRow; wrap?: boolean }) {
  if (!row.body) return wrap ? null : DASH;
  return <span dir="auto" title={wrap ? undefined : row.body} className={cn("block w-fit max-w-full text-start text-[13px] leading-[1.55] text-t1", wrap ? "line-clamp-3 break-words" : "truncate")}>{row.body}</span>;
}

/** The rows by day, newest first. A day's count is over the whole filtered list, not only this page. */
function byDay(feed: Feed) {
  const groups: { day: string; count: number | undefined; rows: FeedRow[] }[] = [];
  for (const row of feed.results) {
    const day = cairoDayOf(row.occurred_at);
    if (groups.at(-1)?.day !== day) groups.push({ day, count: feed.days.find((one) => one.day === day)?.count, rows: [] });
    groups.at(-1)!.rows.push(row);
  }
  return groups;
}

function DayLine({ day, count }: { day: string; count: number | undefined }) {
  const tx = useBoardText();
  const { language } = useT();
  const today = cairoToday();
  const name = day === today ? "Today · section" : day === feedPeriod({ period: "yesterday", from: "", to: "" }, today).asked.from ? "Yesterday" : "";
  return <span className="flex items-center gap-2 text-[12px] font-semibold text-t1">{name && `${tx(name)} · `}{formatDayIn(day, language)}{count !== undefined && <Num className="font-mono text-[11px] font-medium text-t3">{count}</Num>}</span>;
}

/** What people did, newest first, under a line for each day; undefined while loading. */
export function FeedTable({ feed, stages, dim }: { feed: Feed | undefined; stages: Stage[] | undefined; dim: boolean }) {
  const tx = useBoardText();
  const narrow = useNarrow();
  const groups = feed ? byDay(feed) : [];
  if (narrow) {
    return (
      <div aria-busy={!feed} className={cn("flex flex-col gap-3 p-3.5", dim && "opacity-60")}>
        {!feed && <Skeleton aria-hidden className="h-64 rounded-lg" />}
        {groups.map(({ day, count, rows }) => (
          <section key={day} className="flex flex-col">
            <h2 className="m-0"><DayLine day={day} count={count} /></h2>
            <ul className="m-0 list-none p-0">
              {rows.map((row) => (
                <li key={row.id} className="flex flex-col gap-2 border-b border-line py-3">
                  <div className="flex items-start justify-between gap-2"><LeadOf row={row} /><Time row={row} /></div>
                  <div className="flex flex-wrap items-center gap-2"><KindOf row={row} /><ResultOf row={row} /><span dir="auto" className="text-[12px] text-t3">{row.author_name ?? tx("The system")}</span></div>
                  <Said row={row} wrap />
                  {row.to_stage && <MoveOf row={row} stages={stages} />}
                </li>
              ))}
            </ul>
          </section>
        ))}
      </div>
    );
  }
  return (
    <div className="overflow-x-auto px-1.5 pt-1.5 [scrollbar-width:thin]">
      <div role="table" aria-label={tx("Activity")} aria-busy={!feed} className={cn("min-w-[980px]", dim && "opacity-60")}>
        <div role="row" className={cn(COLS, "border-b border-line py-2.5 text-[12px] font-medium text-t3")}>
          <span role="columnheader" aria-sort="descending" className="flex items-center gap-1 whitespace-nowrap font-semibold text-t2">{tx("When · control")}<ArrowDown aria-hidden="true" strokeWidth={1.75} className="size-[11px]" /></span>
          {HEADS.map((name) => <span key={name} role="columnheader" className="whitespace-nowrap">{tx(name)}</span>)}
        </div>
        {!feed && <Skeleton aria-hidden className="my-1.5 h-80 rounded-lg" />}
        {groups.map(({ day, count, rows }) => (
          <div key={day} role="rowgroup" className="flex flex-col gap-0.5 pt-1">
            <div role="row" className="px-3.5 pb-1 pt-3"><span role="cell" aria-colspan={7}><DayLine day={day} count={count} /></span></div>
            {rows.map((row) => (
              <div key={row.id} role="row" className={cn(COLS, "h-[52px] rounded-[10px] hover:bg-soft")}>
                <span role="cell" className="min-w-0"><Time row={row} /></span>
                <span role="cell" className="min-w-0"><span dir="auto" className="block w-fit max-w-full truncate text-[12.5px] text-t2">{row.author_name ?? tx("The system")}</span></span>
                <span role="cell" className="min-w-0"><LeadOf row={row} /></span>
                <span role="cell" className="min-w-0"><KindOf row={row} /></span>
                <span role="cell" className="min-w-0"><ResultOf row={row} /></span>
                <span role="cell" className="min-w-0"><Said row={row} /></span>
                <span role="cell" className="min-w-0"><MoveOf row={row} stages={stages} /></span>
              </div>
            ))}
          </div>
        ))}
      </div>
    </div>
  );
}
