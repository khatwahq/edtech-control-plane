import { useState } from "react";
import { Link } from "react-router";

import { ListHeader } from "@/components/layout/PageHeader";
import { Button } from "@/components/ui/button";
import { SelectField } from "@/components/ui/select-field";
import { Skeleton } from "@/components/ui/skeleton";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { ClientsEmpty, ClientsError, StatusTabs } from "@/features/fleet/ClientsBoard";
import { useT } from "@/i18n";
import { describeApiError } from "@/lib/api/errorMessages";
import { formatDayShortIn, formatWeekdayIn } from "@/lib/datetime";
import { useFilterSet } from "@/lib/useFilterSet";
import { usePageThatExists } from "@/lib/usePageThatExists";
import { useBoardText, useFilledBoardText } from "@/pages/designV2/useBoardText";

import { type FollowUp, useGetAssigneesQuery } from "./crmApi";
import { FollowUpDays } from "./FollowUpDays";
import { FollowUpItem } from "./FollowUpItem";
import { type FollowUpTab, useGetFollowUpCountsQuery, useGetMyFollowUpsQuery } from "./followUpsApi";
import { LeadTabs } from "./leads/LeadTabs";
import { LogLead } from "./leads/LogLead";
import { managesLead } from "./leads/leadLook";

const PAGE_SIZE = 50;

const TABS: { value: FollowUpTab; name: string; empty: string }[] = [
  { value: "overdue", name: "Overdue", empty: "Nothing overdue." },
  { value: "today", name: "Today · section", empty: "Nothing due today." },
  { value: "upcoming", name: "Upcoming", empty: "Nothing coming up." },
  { value: "done", name: "Done · section", empty: "Nothing done yet." },
];

/**
 * The follow-ups (`/crm/follow-ups`): overdue, today's, the coming ones and the done ones, with the server's counts, and
 * the next 7 days beside them. Whoever sees every lead may look at the whole team's or one person's; anyone else sees
 * their own, and there is no such choice. The tab, the day, the person and the page are kept in the URL.
 */
export function FollowUpsPage() {
  const me = useMe();
  const tx = useBoardText();
  const fill = useFilledBoardText();
  const { language } = useT();
  const { values, page, apply, setPage } = useFilterSet(["tab", "day", "assignee"]);
  const [logging, setLogging] = useState<FollowUp>();
  const readsAll = hasPermission(me, "crm.view", "all") || hasPermission(me, "crm.manage", "all");
  const { day } = values;
  const current = TABS.find(({ value }) => value === values.tab) ?? TABS[1]!;
  const assignee = (readsAll && values.assignee) || "me"; // an old link's person at own scope: ignored, not sent
  const notMine = assignee !== "me";
  const people = useGetAssigneesQuery(undefined, { skip: !readsAll }).currentData?.results;
  const counts = useGetFollowUpCountsQuery({ assignee });
  const list = useGetMyFollowUpsQuery(day ? { day, assignee, page } : { tab: current.value, assignee, page });
  const gone = usePageThatExists(list.error, page, setPage);
  const data = list.currentData;
  const first = (page - 1) * PAGE_SIZE + 1;
  const dayName = day && `${formatWeekdayIn(day, language)} ${formatDayShortIn(day, language)}`;
  const title = day ? fill("Follow-ups due {day}", { day: dayName }) : tx(current.name);

  return (
    <section className="flex min-w-0 flex-col gap-[18px]">
      <ListHeader title={tx(notMine ? "Follow-ups" : "My follow-ups")} className="max-md:[&>div]:ms-0" actions={readsAll && (
        <SelectField aria-label={tx("Whose follow-ups")} value={notMine ? assignee : ""} onValueChange={(next) => apply({ assignee: next })} className="h-8 w-[190px]"
          options={[{ value: "", label: tx("Mine") }, { value: "anyone", label: tx("Whole team") }, ...(people ?? []).filter(({ id }) => id !== me?.id).map(({ id, name }) => ({ value: id, label: name }))]} />
      )} />
      <LeadTabs current="/crm/today" />
      <div className="max-w-full overflow-x-auto">
        <StatusTabs label={tx("Follow-up views")} value={day ? "" : current.value} onChange={(tab) => apply({ day: "", tab: tab === "today" ? "" : tab })}
          tabs={TABS.map(({ value, name }) => ({ value, name: tx(name), count: counts.currentData?.tabs[value] }))} />
      </div>
      <div className="grid grid-cols-1 items-start gap-5 xl:grid-cols-[minmax(0,1fr)_250px]">
        <div className="min-w-0 max-xl:order-2">
          {list.isError && !gone ? <ClientsError title={tx("Could not load the follow-ups")} detail={tx(describeApiError(list.error))} retry={() => void list.refetch()} />
            : !data ? <div aria-busy="true" className="flex flex-col gap-3"><Skeleton aria-hidden className="h-16 rounded-xl" /><Skeleton aria-hidden className="h-16 rounded-xl" /><Skeleton aria-hidden className="h-16 rounded-xl" /></div>
              : !data.results.length ? (
                <ClientsEmpty icon="users" title={day ? fill("Nothing due on {day}.", { day: dayName }) : tx(current.empty)}
                  text={tx(notMine ? "For the people chosen." : "Follow-ups are set on a lead, or when you log an action.")}
                  actions={<Button asChild variant="secondary"><Link to="/crm/leads">{tx("All leads")}</Link></Button>} />
              ) : (
                <section aria-labelledby="follow-ups-shown" className="flex flex-col gap-3.5 rounded-xl border border-line p-[18px] max-sm:p-4">
                  <h2 id="follow-ups-shown" className="m-0 text-[14px] font-semibold text-t1">{title}</h2>
                  <ul aria-labelledby="follow-ups-shown" className="m-0 flex list-none flex-col gap-3 p-0">
                    {data.results.map((row) => <FollowUpItem key={row.id} followUp={row} canWork={managesLead(me, row.prospect_assignee)} showLead showAssignee={notMine} onLog={() => setLogging(row)} />)}
                  </ul>
                  {(data.previous || data.next) && (
                    <div className="flex flex-wrap items-center gap-2 border-t border-line pt-3">
                      <span className="text-[12.5px] text-t3">{fill("{first} to {last} of {count}", { first, last: first + data.results.length - 1, count: data.count })}</span>
                      <Button type="button" variant="secondary" size="compact" disabled={!data.previous} onClick={() => setPage(page - 1)}>{tx("Previous")}</Button>
                      <Button type="button" variant="secondary" size="compact" disabled={!data.next} onClick={() => setPage(page + 1)}>{tx("Next")}</Button>
                    </div>
                  )}
                </section>
              )}
        </div>
        <FollowUpDays days={counts.currentData?.days} selected={day} onSelect={(next) => apply({ day: next })} />
      </div>
      {logging && <LogLead key={logging.id} id={logging.prospect} completes={logging.id} onClose={() => setLogging(undefined)} />}
    </section>
  );
}
