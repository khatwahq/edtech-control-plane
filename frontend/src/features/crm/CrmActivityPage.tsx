import { File } from "lucide-react";

import { KpiStrip } from "@/components/ds/KpiStrip";
import { ListHeader } from "@/components/layout/PageHeader";
import { Button } from "@/components/ui/button";
import { PeriodSegments } from "@/components/ui/period-filter";
import { SelectField } from "@/components/ui/select-field";
import { TooltipProvider } from "@/components/ui/tooltip";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { ClientsEmpty, ClientsError, SoonButton } from "@/features/fleet/ClientsBoard";
import { describeApiError } from "@/lib/api/errorMessages";
import { cairoToday } from "@/lib/datetime";
import { useFilterSet } from "@/lib/useFilterSet";
import { usePageThatExists } from "@/lib/usePageThatExists";
import { useBoardText, useFilledBoardText } from "@/pages/designV2/useBoardText";

import { OUTCOME_TEXT, textOf } from "./codes";
import { useGetActivityFeedQuery, useGetActivitySummaryQuery, useGetAssigneesQuery, useGetCrmOptionsQuery } from "./crmApi";
import { FeedTable } from "./leads/FeedTable";
import { FEED_FILTERS, FEED_KINDS, FEED_PERIODS, feedPeriod, resultsOf } from "./leads/feedViews";
import { LeadTabs } from "./leads/LeadTabs";
import { SellersTable } from "./leads/SellersTable";

const PAGE = 50;

/** The leads' activity (Screen 73): this week's figures, each salesperson's, and every action on every lead the person may see. */
export function CrmActivityPage() {
  const me = useMe();
  const tx = useBoardText();
  const fill = useFilledBoardText();
  const { values, page, apply, setPage } = useFilterSet(FEED_FILTERS);
  const readsAll = hasPermission(me, "crm.view", "all") || hasPermission(me, "crm.manage", "all");
  const people = useGetAssigneesQuery(undefined, { skip: !readsAll }).currentData?.results;
  const stages = useGetCrmOptionsQuery().currentData?.stages;
  const summary = useGetActivitySummaryQuery();
  const { name: period, asked } = feedPeriod(values, cairoToday());
  const { seller, kind, outcome, stage } = values;
  const feed = useGetActivityFeedQuery({ ...asked, seller, kind, outcome, stage, page });
  const gone = usePageThatExists(feed.error, page, setPage);

  const totals = summary.currentData?.totals;
  const say = (value: number | undefined) => value ?? "—";
  const data = feed.currentData;
  const first = (page - 1) * PAGE + 1;
  const filtered = Boolean(seller || kind || outcome || stage);
  const choose = "h-8 max-md:w-full";

  return (
    <TooltipProvider>
      <section className="flex min-w-0 flex-col gap-[18px]">
        <ListHeader title={tx("Activity")} note={tx(readsAll ? "Every action on every lead, newest first" : "Every action on your leads, newest first")} actions={<SoonButton><File aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("Export Excel")}</SoonButton>} className="max-md:[&>div]:ms-0 max-md:[&>div]:flex-wrap" />
        <LeadTabs current="/crm/activity" />
        {summary.isError ? <ClientsError title={tx("We could not load the figures")} detail={tx(describeApiError(summary.error))} retry={() => void summary.refetch()} /> : (
          <>
            <KpiStrip className="[&>div]:py-3.5" items={[
              { label: tx("Calls today"), value: say(totals?.calls_today), subline: totals && fill("{n} answered", { n: totals.answered_today }) },
              { label: tx("Calls this week · section"), value: say(totals?.calls_week), subline: tx("Week starts Saturday") },
              { label: tx("Leads contacted"), value: say(totals?.leads_contacted_week), subline: tx("this week") },
              { label: tx("Follow-ups done"), value: say(totals?.followups_done_week), subline: totals && (totals.followups_overdue ? fill("{n} still overdue", { n: totals.followups_overdue }) : tx("None overdue")), tone: totals?.followups_overdue ? "danger" : "neutral" },
            ]} />
            <SellersTable sellers={summary.currentData?.sellers} />
          </>
        )}
        <div className="flex flex-wrap items-center gap-2 max-md:grid max-md:grid-cols-2">
          <PeriodSegments className="max-md:col-span-2" value={period} custom={{ from: values.from, to: values.to }} options={FEED_PERIODS.map(({ value, name }) => ({ value, label: tx(name) }))}
            onSelect={(next) => apply({ period: next === "7d" ? "" : next, from: "", to: "" })} onCustom={(from, to) => apply({ period: "custom", from, to })} />
          <SelectField aria-label={tx("Salesperson")} value={seller} onValueChange={(next) => apply({ seller: next })} className={`${choose} w-[170px]`}
            options={[{ value: "", label: tx("Salesperson: all") }, { value: "me", label: tx("Me") }, ...(people ?? []).filter(({ id }) => id !== me?.id).map(({ id, name }) => ({ value: id, label: name }))]} />
          <SelectField aria-label={tx("Kind")} value={kind} onValueChange={(next) => apply({ kind: next, outcome: resultsOf(next).includes(outcome) ? outcome : "" })} className={`${choose} w-[140px]`}
            options={[{ value: "", label: tx("Kind: all") }, ...FEED_KINDS.map(({ value, name }) => ({ value, label: tx(name) }))]} />
          <SelectField aria-label={tx("Result")} value={outcome} onValueChange={(next) => apply({ outcome: next })} disabled={!resultsOf(kind).length} className={`${choose} w-[150px]`}
            options={[{ value: "", label: tx("Result: all") }, ...resultsOf(kind).map((value) => ({ value, label: tx(value === "held" ? "Held · control" : textOf(OUTCOME_TEXT, value)) }))]} />
          <SelectField aria-label={tx("Stage")} value={stage} onValueChange={(next) => apply({ stage: next })} className={`${choose} w-[150px]`}
            options={[{ value: "", label: tx("Stage: all") }, ...(stages ?? []).filter((one) => one.is_active || one.slug === stage).map(({ slug, name }) => ({ value: slug, label: tx(name) }))]} />
        </div>
        {feed.isError && !gone ? <ClientsError title={tx("We could not load the activity")} detail={tx(describeApiError(feed.error))} retry={() => void feed.refetch()} />
          : data?.count === 0 ? (
            <ClientsEmpty icon="search" title={tx("Nothing was done in this period")} text={tx(filtered ? "Choose a longer period, or clear the filters." : "Calls, messages, meetings and notes show here once they are logged.")}
              actions={filtered && <Button type="button" variant="secondary" onClick={() => apply({ seller: "", kind: "", outcome: "", stage: "" })}>{tx("Clear all")}</Button>} />
          ) : (
            <div className="overflow-hidden rounded-xl border border-line">
              <FeedTable feed={data} stages={stages} dim={feed.isFetching && Boolean(data)} />
              {data && (
                <div className="flex min-h-[46px] flex-wrap items-center gap-2 border-t border-line px-3.5 py-1.5">
                  <span className="text-[12.5px] text-t3">{fill("{first} to {last} of {count}", { first, last: first + data.results.length - 1, count: data.count })}</span>
                  {(data.previous || data.next) && <span className="flex gap-2"><Button type="button" variant="secondary" size="compact" disabled={!data.previous} onClick={() => setPage(page - 1)}>{tx("Previous")}</Button><Button type="button" variant="secondary" size="compact" disabled={!data.next} onClick={() => setPage(page + 1)}>{tx("Next")}</Button></span>}
                </div>
              )}
            </div>
          )}
      </section>
    </TooltipProvider>
  );
}
