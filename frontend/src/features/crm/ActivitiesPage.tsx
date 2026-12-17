import { Clock, ScrollText } from "lucide-react";
import { Link } from "react-router";

import { FilterSelect } from "@/components/crm/FilterSelect";
import { PageHeader } from "@/components/crm/PageHeader";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { QueryError } from "@/components/ui/query-error";
import { Skeleton } from "@/components/ui/skeleton";
import { formatExact } from "@/lib/datetime";
import { useUrlFilter } from "@/lib/useUrlFilters";
import { cn } from "@/lib/utils";

import { type FeedActivity, useGetActivitiesQuery } from "./activitiesApi";
import { ACTIVITY_KIND_TEXT, OUTCOME_TEXT, textOf } from "./codes";
import { type Stage, useGetAssigneesQuery, useGetCrmOptionsQuery } from "./crmApi";
import { StageBadge, TonePill } from "./look";

const PAGE_SIZE = 50;

// FilterSelect reserves "any" for the default option (Today).
const PERIODS: [string, string][] = [
  ["3d", "Last 3 days"], ["week", "Last week"], ["month", "Last month"], ["any-time", "Any time"],
];
const LEAD_TYPES: [string, string][] = [["fresh", "Fresh"], ["cold", "Cold"]];
const ACTIVITY_TYPES: [string, string][] = ["call", "whatsapp", "meeting", "demo", "note"]
  .map((kind) => [kind, textOf(ACTIVITY_KIND_TEXT, kind)]);

type OutcomeTone = "success" | "warning" | "danger" | "neutral";

const OUTCOME_TONES = new Map<string, OutcomeTone>([
  ["answered", "success"], ["replied", "success"], ["held", "success"],
  ["no_answer", "warning"], ["no_reply", "warning"], ["no_show", "warning"],
  ["busy", "danger"], ["wrong_number", "danger"], ["cancelled", "danger"],
]);

const CARD_COLORS: Record<OutcomeTone, string> = {
  success: "border-emerald-100 bg-emerald-50 hover:bg-emerald-100",
  warning: "border-orange-100 bg-orange-50 hover:bg-orange-100",
  danger: "border-red-100 bg-red-50 hover:bg-red-100",
  neutral: "border-gray-200 bg-white hover:bg-gray-50",
};

function useFilters() {
  const [period, setPeriod] = useUrlFilter("period", "today");
  const [user, setUser] = useUrlFilter("user", "all");
  const [leadType, setLeadType] = useUrlFilter("lead_type", "all");
  const [kind, setKind] = useUrlFilter("kind", "all");
  const [pageValue, setPage] = useUrlFilter("page", "1");
  const requestedPage = Number(pageValue);
  const page = Number.isSafeInteger(requestedPage) && requestedPage > 0 ? requestedPage : 1;

  function choose(setValue: (value: string) => void, value: string) {
    setValue(value);
    setPage("1");
  }

  return { period, setPeriod, user, setUser, leadType, setLeadType, kind, setKind, page, setPage, choose };
}

function ActivityCard({ row, stages }: { row: FeedActivity; stages: Stage[] | undefined }) {
  const tone = OUTCOME_TONES.get(row.outcome) ?? "neutral";
  return (
    <li className="break-inside-avoid">
      <article className={cn("rounded-lg border p-4 transition-all duration-200", CARD_COLORS[tone])}>
        <header className="mb-4 flex flex-wrap items-start justify-between gap-3">
          <div className="flex min-w-0 items-center gap-3">
            <div className="rounded-full bg-white/60 p-2 text-gray-600">
              <ScrollText className="h-5 w-5" aria-hidden="true" />
            </div>
            <div className="min-w-0">
              <h3 className="flex flex-wrap items-center gap-2 font-medium text-gray-900">
                <Link className="min-w-0 break-words hover:text-primary hover:underline"
                  to={`/crm/leads/${encodeURIComponent(row.prospect)}`}>{row.prospect_name}</Link>
                {row.prospect_deleted && <TonePill tone="neutral">Deleted</TonePill>}
              </h3>
              <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm text-gray-500">
                <span className="break-words">{row.author_name ?? "System"}</span>
                <span className="inline-flex items-center gap-1">
                  <Clock className="h-4 w-4" aria-hidden="true" />
                  <time dateTime={row.occurred_at}>{formatExact(row.occurred_at)}</time>
                </span>
              </p>
            </div>
          </div>
          <StageBadge slug={row.prospect_stage} stages={stages} />
        </header>
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2 border-b pb-4">
          <p className="text-xl text-gray-900">{textOf(ACTIVITY_KIND_TEXT, row.kind)}</p>
          {row.outcome && <TonePill tone={tone}>{textOf(OUTCOME_TEXT, row.outcome)}</TonePill>}
          {row.duration_minutes != null && <span className="text-sm text-gray-600">{row.duration_minutes} min</span>}
        </div>
        {row.body && (
          <dl className="mt-4 text-sm">
            <dt className="mb-1 text-gray-500">Feedback</dt>
            <dd className="whitespace-pre-line break-words font-medium text-gray-700">{row.body}</dd>
          </dl>
        )}
      </article>
    </li>
  );
}

function ActivitySkeletons() {
  return (
    <div role="status" aria-label="Loading activities" className="columns-1 md:columns-2 gap-6 space-y-6">
      {Array.from({ length: 4 }, (_, index) => (
        <div key={index} className="break-inside-avoid rounded-lg border bg-white p-4">
          <div className="mb-4 flex items-center gap-3">
            <Skeleton className="h-10 w-10 rounded-full" />
            <div><Skeleton className="mb-2 h-4 w-24" /><Skeleton className="h-3 w-32" /></div>
          </div>
          <Skeleton className="h-16 w-full" />
        </div>
      ))}
    </div>
  );
}

export function ActivitiesPage() {
  const filters = useFilters();
  const assignees = useGetAssigneesQuery();
  const people = assignees.isSuccess ? assignees.currentData?.results : undefined;
  const stages = useGetCrmOptionsQuery().currentData?.stages;
  const hasPerson = Boolean(filters.user && filters.user !== "all");
  const activities = useGetActivitiesQuery({
    period: filters.period,
    user: people ? filters.user : "all",
    lead_type: filters.leadType,
    kind: filters.kind,
    page: filters.page,
  }, { skip: hasPerson && assignees.isLoading });
  const result = activities.currentData;
  const totalPages = Math.max(1, Math.ceil((result?.count ?? 0) / PAGE_SIZE));

  return (
    <div className="container min-w-0 bg-gray-50">
      <PageHeader title="Activities" subtitle="Review calls, messages, meetings, demos and notes logged on leads." />
      <div className="px-6 mt-8">
        <div className="bg-white rounded-xl shadow-sm p-6 mb-8 transition-all duration-300 hover:shadow-md">
          <div className="grid grid-cols-1 md:grid-cols-4 gap-6">
            <FilterSelect label="Time period" placeholder="Today" options={PERIODS}
              value={filters.period === "any" ? "any-time" : filters.period === "today" ? "" : filters.period}
              onValueChange={(value) => filters.choose(filters.setPeriod, value === "any-time" ? "any" : value || "today")} />
            {people && (
              <FilterSelect label="Person" placeholder="All people" value={hasPerson ? filters.user : ""}
                options={people.map(({ id, name }) => [id, name])}
                onValueChange={(value) => filters.choose(filters.setUser, value || "all")} />
            )}
            <FilterSelect label="Lead type" placeholder="All" options={LEAD_TYPES}
              value={filters.leadType === "all" ? "" : filters.leadType}
              onValueChange={(value) => filters.choose(filters.setLeadType, value || "all")} />
            <FilterSelect label="Activity type" placeholder="All" options={ACTIVITY_TYPES}
              value={filters.kind === "all" ? "" : filters.kind}
              onValueChange={(value) => filters.choose(filters.setKind, value || "all")} />
          </div>
        </div>
        {activities.isError ? (
          <QueryError title="Could not load activities" error={activities.error} retry={activities.refetch} />
        ) : !result ? (
          <ActivitySkeletons />
        ) : !result.results.length ? (
          <EmptyState icon={ScrollText} title="No activities found" />
        ) : (
          <>
            <ol aria-label="Activities" className="columns-1 md:columns-2 gap-6 mb-5 space-y-6">
              {result.results.map((row) => <ActivityCard key={row.id} row={row} stages={stages} />)}
            </ol>
            <nav aria-label="Activities pages" className="flex flex-wrap items-center justify-between gap-3 pb-6">
              <Button type="button" variant="outline" disabled={filters.page <= 1}
                onClick={() => filters.setPage(String(filters.page - 1))}>Previous</Button>
              <span className="text-sm text-gray-600">Page {filters.page} of {totalPages}</span>
              <Button type="button" variant="outline" disabled={filters.page >= totalPages}
                onClick={() => filters.setPage(String(filters.page + 1))}>Next</Button>
            </nav>
          </>
        )}
      </div>
    </div>
  );
}
