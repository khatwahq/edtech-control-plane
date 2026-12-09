import { CalendarCheck } from "lucide-react";

import { FilterSelect } from "@/components/crm/FilterSelect";
import { NumberedPagination } from "@/components/crm/NumberedPagination";
import { PageHeader } from "@/components/crm/PageHeader";
import { StatusPills } from "@/components/crm/StatusPills";
import { EmptyState } from "@/components/ui/empty-state";
import { QueryError } from "@/components/ui/query-error";
import { Skeleton } from "@/components/ui/skeleton";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { formatDayShort, formatWeekday } from "@/lib/datetime";
import { useUrlFilter } from "@/lib/useUrlFilters";

import { useGetAssigneesQuery } from "./crmApi";
import { FollowUpDays } from "./FollowUpDays";
import { FollowUpItem } from "./FollowUpItem";
import { type FollowUpTab, useGetFollowUpCountsQuery, useGetMyFollowUpsQuery } from "./followUpsApi";

const PAGE_SIZE = 50;

const TABS: { value: FollowUpTab; name: string; empty: string }[] = [
  { value: "overdue", name: "Overdue", empty: "Nothing overdue." },
  { value: "today", name: "Today", empty: "Nothing due today." },
  { value: "upcoming", name: "Upcoming", empty: "Nothing coming up." },
  { value: "done", name: "Done", empty: "Nothing done yet." },
];

function isTab(value: string): value is FollowUpTab {
  return TABS.some((tab) => tab.value === value);
}

/**
 * "My follow-ups" (`/crm/follow-ups`; docs/design/crm.md §6, the Deal CRM's pages/todos/Todos.tsx with
 * components/todos/SpecificTodos.tsx): pills Overdue, Today, Upcoming and Done with the server's counts on the
 * caller's scope, the list, and the next 7 days with their counts beside it. A holder of crm.view or crm.manage at
 * scope all may look at everyone's or one person's (§5.3); at own the list is the caller's and there is no filter.
 * The tab, the day, the person and the page are kept in the URL.
 */
export function FollowUpsPage() {
  const me = useMe();
  const canManage = hasPermission(me, "crm.manage");
  const readsAll = hasPermission(me, "crm.view", "all") || hasPermission(me, "crm.manage", "all");
  const [tabValue, setTab] = useUrlFilter("tab", "today");
  const [day, setDay] = useUrlFilter("day", "");
  const [chosenAssignee, setAssignee] = useUrlFilter("assignee", "me");
  const [pageValue, setPage] = useUrlFilter("page", "1");
  const tab = isTab(tabValue) ? tabValue : "today";
  const assignee = readsAll ? chosenAssignee : "me"; // an old link's person filter at own scope: ignored, not sent
  const page = Math.max(1, Number(pageValue) || 1);
  const people = useGetAssigneesQuery(undefined, { skip: !readsAll }).currentData?.results;
  const counts = useGetFollowUpCountsQuery({ assignee });
  const list = useGetMyFollowUpsQuery(day ? { day, assignee, page } : { tab, assignee, page });
  const rows = list.currentData?.results;
  const current = TABS.find((candidate) => candidate.value === tab)!;
  const notMine = assignee !== "me";

  function choose(change: () => void) {
    change();
    setPage("1");
  }

  return (
    <section className="container min-w-0">
      <PageHeader title="My follow-ups" sentenceCase />
      <div className="mt-4 flex flex-wrap items-end justify-between gap-4">
        <div className="min-w-0 flex-1">
          <StatusPills aria-label="Follow-up views" selectedStage={day ? "" : tab}
            onStageChange={(value) => choose(() => { setDay(""); setTab(value); })}
            stages={TABS.map(({ value, name }) => ({ value, name, count: counts.currentData?.tabs[value] }))} />
        </div>
        {readsAll && (
          <div className="w-64">
            <FilterSelect label="Whose follow-ups" placeholder="Mine" value={assignee === "me" ? "" : assignee}
              onValueChange={(value) => choose(() => setAssignee(value || "me"))}
              options={[["anyone", "Everyone"], ...(people ?? []).filter((person) => person.id !== me?.id).map((person) => [person.id, person.name] as [string, string])]} />
          </div>
        )}
      </div>

      <div className="mt-6 grid grid-cols-1 md:grid-cols-4 gap-6">
        <div className="col-span-1 order-2 md:order-1 md:col-span-3 min-w-0">
          <h2 className="sr-only">{day ? `Due ${formatWeekday(day)} ${formatDayShort(day)}` : current.name}</h2>
          {list.isError ? (
            <QueryError title="Could not load the follow-ups" error={list.error} retry={list.refetch} />
          ) : !rows ? (
            <div className="space-y-4" aria-busy="true">
              {[1, 2, 3].map((key) => <Skeleton key={key} className="h-32 w-full" />)}
            </div>
          ) : rows.length === 0 ? (
            <EmptyState icon={CalendarCheck}
              title={day ? `Nothing due on ${formatWeekday(day)} ${formatDayShort(day)}.` : current.empty}
              description={notMine ? "For the people chosen." : "Follow-ups are set on a prospect, or when you log an activity."} />
          ) : (
            <>
              <ul aria-label={day ? `Follow-ups due ${formatWeekday(day)} ${formatDayShort(day)}` : `${current.name} follow-ups`} className="space-y-4">
                {rows.map((row) => <FollowUpItem key={row.id} followUp={row} canManage={canManage} showAssignee={notMine} />)}
              </ul>
              {(list.currentData?.count ?? 0) > PAGE_SIZE && (
                <div className="mt-4 flex justify-end">
                  <NumberedPagination page={page} totalPages={Math.ceil((list.currentData?.count ?? 0) / PAGE_SIZE)}
                    setPage={(next) => setPage(String(next))} hasPrevious={Boolean(list.currentData?.previous)}
                    hasNext={Boolean(list.currentData?.next)} busy={list.isFetching} />
                </div>
              )}
            </>
          )}
        </div>
        <div className="order-1 md:order-2">
          <FollowUpDays days={counts.currentData?.days} selected={day} onSelect={(value) => choose(() => setDay(value))} />
        </div>
      </div>
    </section>
  );
}
