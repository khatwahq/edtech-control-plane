import type { RowSelectionState, SortingState } from "@tanstack/react-table";
import { Contact, X } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate } from "react-router";

import { CrmDataTable, type ColumnDef } from "@/components/crm/CrmDataTable";
import { FilterDrawer, type FilterGroup } from "@/components/crm/FilterDrawer";
import { ListToolbar } from "@/components/crm/ListToolbar";
import { PageHeader } from "@/components/crm/PageHeader";
import { SelectionBar } from "@/components/crm/SelectionBar";
import { StatusPills } from "@/components/crm/StatusPills";
import { ViewButton } from "@/components/crm/ViewButton";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { FormError } from "@/components/ui/field";
import { QueryError } from "@/components/ui/query-error";
import { RelativeDay } from "@/components/ui/when";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { formatExact, formatInstantDay } from "@/lib/datetime";
import { useFilterSet } from "@/lib/useFilterSet";

import { crmErrorText } from "./codes";
import {
  type LeadList, type Prospect, type ProspectFilters, useGetAssigneesQuery, useGetCrmOptionsQuery, useGetProspectCountsQuery,
  useGetProspectsQuery, useLookupProspectsMutation,
} from "./crmApi";
import { looksLikeContact, maySearchAsYouType, shortTime } from "./format";
import { ListActionButton } from "./LeadListActions";
import { LeadListChips } from "./LeadSubLists";
import { FollowUpStatusPill, StageBadge } from "./look";
import { AssignDialog } from "./PipelineDialogs";
import { ProspectsBoard, ViewToggle } from "./ProspectsBoard";
import { ProspectEditor } from "./ProspectForm";

// Only list filters, never a contact: a phone number or an email address goes through the POST lookup (§2.6, §7).
// `view` is the table/board toggle (PR C4): in the URL, never in browser storage.
const FILTERS = [
  "list", "search", "stage", "assignee", "source", "subject", "next", "lost_reason", "include_closed",
  "created_from", "created_to", "activity_from", "activity_to", "sort", "view",
] as const;
type Values = Record<(typeof FILTERS)[number], string>;
type DrawerField = Exclude<keyof Values, "list" | "search" | "sort" | "view">;
/** What the board leaves out of the list's filters: its columns are the stages, and it has no pages of its own. */
const NOT_ON_BOARD = ["stage", "include_closed"] as const;

/** The columns the server sorts by (§7: last activity, next follow-up, created, name), as its `sort` names them. */
const SORTABLE: Record<string, string> = {
  name: "name", next_follow_up: "next_follow_up", last_activity_at: "last_activity_at", created_at: "created_at",
};

/**
 * Below this window width Source, Subject, Last activity and Created start hidden (the Columns menu shows them again),
 * so the list fits beside the sidebar without scrolling sideways (the Supervisor's 01:35 fix: at 1440 "Next follow-up"
 * was cut at the edge; 14:20: then "Created" was; with Created hidden the Actions column was still 77 px short).
 */
const WIDE = 1600;

/** A lost prospect allows only Reopen (docs/design/crm.md §2.2): it is never selected for a bulk assignment. */
const assignable = (prospect: Prospect) => prospect.stage !== "lost";

/** The sub-lists (docs/design/crm.md §12): their page titles and what an empty one says. */
const LISTS: Record<LeadList, { title: string; empty: string }> = {
  all: { title: "Leads", empty: "No leads yet" },
  fresh: { title: "Fresh leads", empty: "No fresh leads" },
  cold: { title: "Cold leads", empty: "No cold leads" },
  mine: { title: "My leads", empty: "No leads are assigned to you" },
  rotated: { title: "Rotated leads", empty: "No lead has been rotated" },
  archived: { title: "Archived leads", empty: "No archived leads" },
  deleted: { title: "Deleted leads", empty: "No deleted leads" },
};
const listOf = (value: string): LeadList => (Object.hasOwn(LISTS, value) ? (value as LeadList) : "all");

function sortingOf(sort: string): SortingState {
  if (!sort) return [];
  const desc = sort.startsWith("-");
  return [{ id: desc ? sort.slice(1) : sort, desc }];
}

/**
 * Which pill a URL is: a stage, or one of the views across stages ("All open", "Mine", "No next step"). A next
 * follow-up status other than "none" chosen in the drawer is no pill.
 */
function pillOf({ stage, assignee, next }: Values): string {
  if (stage) return next ? "" : stage;
  if (next === "none") return "none";
  if (next) return "";
  return assignee === "me" ? "mine" : "open";
}

function NextFollowUp({ prospect }: { prospect: Prospect }) {
  const next = prospect.next_follow_up;
  if (!next) return <span className="text-gray-500">No next step</span>;
  return (
    <div className="flex flex-col items-start gap-1">
      <FollowUpStatusPill status={next.status} />
      <span className="text-xs text-gray-500"><RelativeDay value={next.due_on} />{next.due_time ? `, ${shortTime(next.due_time)}` : ""}</span>
    </div>
  );
}

/**
 * Prospects (`/crm`; docs/design/crm.md §6, §7), the Deal CRM's AllLeads and MyLeads: the hero, the pills with the
 * server's scoped counts, the search (name and brand; a phone or email is an exact POST lookup, never in the URL), the
 * filter drawer and the sort (in the URL), the table paged by the server (50 at most), and Assign for the selected rows
 * (crm.assign only; a lost row cannot be selected). No phone or email column, no export, no bulk delete, no "select all
 * matching".
 *
 * `?view=board` shows the same prospects as a board (PR C4, ProspectsBoard): the search, the lookup and the drawer
 * apply to it too; the pills and the selection do not (its columns are the stages).
 */
/**
 * A drawer filter's choices: the active rows of a pipeline list (PR C7: a deactivated one is no longer offered), plus
 * the one the URL already names, so a filter set before it was deactivated still shows what it is.
 */
function offered(rows: { slug: string; name: string; is_active: boolean }[] | undefined, chosen: string | undefined): [string, string][] {
  return (rows ?? []).filter((row) => row.is_active || row.slug === chosen).map((row) => [row.slug, row.name]);
}

export function ProspectsPage() {
  const me = useMe();
  const navigate = useNavigate();
  const canManage = hasPermission(me, "crm.manage");
  const canAssign = hasPermission(me, "crm.assign", "all");
  const [canArchive, canDelete, canRestore, canPurge] = ["crm.archive", "crm.delete", "crm.restore", "crm.purge"].map((key) => hasPermission(me, key));
  const readsAll = hasPermission(me, "crm.view", "all") || hasPermission(me, "crm.manage", "all");
  const { values, page, apply, setPage } = useFilterSet(FILTERS);
  const list = listOf(values.list);
  const work = list !== "archived" && list !== "deleted"; // the lists whose leads are being worked
  const board = values.view === "board" && list === "all";
  const manageAll = hasPermission(me, "crm.manage", "all");
  const options = useGetCrmOptionsQuery().currentData;
  const people = useGetAssigneesQuery(undefined, { skip: !readsAll && !canAssign }).currentData?.results;

  // the lookup: its value stays in this component's state, its answer too; neither reaches the URL or the store
  const [lookup, setLookup] = useState<string | null>(null);
  const [found, setFound] = useState<Prospect[] | null>(null);
  const [lookupError, setLookupError] = useState<unknown>(null);
  const [runLookup, lookupState] = useLookupProspectsMutation();
  async function search(text: string) {
    if (!looksLikeContact(text)) {
      setLookup(null); setFound(null); setLookupError(null);
      apply({ search: text });
      return;
    }
    setLookup(text); setFound(null); setLookupError(null);
    if (values.search) apply({ search: "" });
    const request = runLookup(text.includes("@") ? { email: text } : { phone: text });
    const result = await request;
    request.reset(); // neither the number nor the answer is kept in the store
    if (result.error) setLookupError(result.error);
    else setFound(result.data.results);
  }
  function clearLookup() {
    setLookup(null); setFound(null); setLookupError(null);
  }

  const listValues: Omit<Values, "view"> = { ...values };
  delete (listValues as Partial<Values>).view;
  const filters: ProspectFilters = { ...listValues, page };
  const prospects = useGetProspectsQuery({ ...filters, list: list === "all" ? "" : list }, { skip: lookup !== null || board });
  // the pills' counts: the search and the drawer apply; the pills' own filters (stage, next, "Mine") do not
  const countFilters: ProspectFilters = { ...listValues, stage: "", next: "", include_closed: "", sort: "", assignee: values.assignee === "me" ? "" : values.assignee };
  const counts = useGetProspectCountsQuery(countFilters, { skip: board }).currentData;
  // the board: the same search and drawer filters on every column; its column counts take "Mine" and the next status
  const boardFilters: ProspectFilters = { ...listValues, stage: "", include_closed: "" };
  const boardCounts = useGetProspectCountsQuery({ ...boardFilters, sort: "", board: "true" }, { skip: !board || lookup !== null }).currentData;

  const rows: Prospect[] = useMemo(
    () => (lookup !== null ? found ?? [] : prospects.currentData?.results ?? []),
    [lookup, found, prospects.currentData],
  );
  const [selection, setSelection] = useState<RowSelectionState>({});
  const listKey = JSON.stringify([values, page, lookup]);
  useEffect(() => setSelection({}), [listKey]);
  const selectedRows = rows.filter((prospect) => selection[prospect.id]);
  const chosen = selectedRows.filter(assignable);
  // what the selected rows may be given, by list and permission (the server decides again, per action)
  const bulk = {
    assign: canAssign && work && chosen.length > 0,
    archive: canArchive && work, unarchive: canArchive && list === "archived",
    delete: canDelete && list !== "deleted", restore: canRestore && list === "deleted", purge: canPurge && list === "deleted",
  };
  const listActions = (canArchive && (work || list === "archived")) || (canDelete && list !== "deleted") || (canRestore && list === "deleted") || (canPurge && list === "deleted");
  const canSelect = listActions || (canAssign && work);

  const stages = options?.stages;
  const openStages = (stages ?? []).filter((stage) => stage.kind === "open" && (stage.is_active || (counts?.stages[stage.slug] ?? 0) > 0));
  const keep = values.assignee === "me" ? "" : values.assignee;
  const pills = [
    { value: "open", name: "All open", count: counts?.open, filter: { stage: "", next: "", assignee: keep } },
    { value: "mine", name: "Mine", count: counts?.mine, filter: { stage: "", next: "", assignee: "me" } },
    { value: "none", name: "No next step", count: counts?.no_next_step, filter: { stage: "", next: "none", assignee: keep } },
    ...openStages.map((stage) => ({ value: stage.slug, name: stage.name, count: counts?.stages[stage.slug], filter: { stage: stage.slug, next: "", assignee: keep } })),
    { value: "lost", name: "Lost", count: counts?.stages.lost, filter: { stage: "lost", next: "", assignee: keep } },
    { value: "converted", name: "Converted", count: counts?.stages.converted, filter: { stage: "converted", next: "", assignee: keep } },
  ];

  const allGroups: FilterGroup<DrawerField>[] = [
    {
      title: "Pipeline",
      fields: [
        { name: "stage", label: "Stage", placeholder: "Any open stage", options: offered(stages, values.stage) },
        { name: "include_closed", label: "Lost and converted", placeholder: "Not included", options: [["true", "Included"]] },
        { name: "lost_reason", label: "Lost reason", placeholder: "Any reason", options: offered(options?.lost_reasons, values.lost_reason) },
      ],
    },
    {
      title: "People and source",
      fields: [
        {
          name: "assignee", label: "Assignee", placeholder: "Anyone",
          // a person or "unassigned" only at scope all (§7); under own every visible prospect is the caller's
          options: readsAll ? [["me", "Me"], ["unassigned", "Unassigned"], ...(people ?? []).filter((person) => person.id !== me?.id).map((person) => [person.id, person.name] as [string, string])] : [["me", "Me"]],
        },
        { name: "source", label: "Source", placeholder: "Any source", options: offered(options?.sources, values.source) },
        { name: "subject", label: "Subject", placeholder: "Part of the subject", kind: "text" },
      ],
    },
    {
      title: "Follow-ups and dates",
      fields: [
        { name: "next", label: "Next follow-up", placeholder: "Any", options: [["none", "No next step"], ["upcoming", "Upcoming"], ["due", "Due"], ["overdue", "Overdue"]] },
        { name: "created_from", to: "created_to", label: "Created between", kind: "daterange" },
        { name: "activity_from", to: "activity_to", label: "Last activity between", kind: "daterange" },
      ],
    },
  ];
  // on the board the columns are the stages: no stage filter, and Lost and Converted are always there
  const filterGroups = board
    ? allGroups.map((group) => ({ ...group, fields: group.fields.filter((field) => !(NOT_ON_BOARD as readonly string[]).includes(field.name)) }))
    : allGroups;
  const drawerValues = Object.fromEntries(filterGroups.flatMap((group) => group.fields)
    .flatMap((field) => ("to" in field ? [field.name, field.to] : [field.name]))
    .map((name) => [name, values[name]])) as Record<DrawerField, string>;

  const columns = useMemo<ColumnDef<Prospect, unknown>[]>(() => [
    {
      id: "name",
      accessorFn: (prospect) => prospect.name,
      meta: { label: "Name" },
      header: "Name",
      cell: ({ row: { original: prospect } }) => (
        <div className="text-left w-28 sm:w-40 font-medium">
          <Link to={`/crm/leads/${prospect.id}`} className="text-primary hover:underline break-words">{prospect.name}</Link>
        </div>
      ),
    },
    {
      id: "kind", accessorFn: (prospect) => (prospect.kind === "cold" ? "Cold" : "Fresh"), meta: { label: "Type", hideable: true }, header: "Type", enableSorting: false,
    },
    ...(work ? [] : [    {
        id: "removed", meta: { label: list === "deleted" ? "Deleted" : "Archived" }, header: list === "deleted" ? "Deleted" : "Archived", enableSorting: false,
        accessorFn: (prospect) => (list === "deleted" ? prospect.deleted_at : prospect.archived_at) ?? "",
        cell: ({ row: { original: prospect } }) => {
          const at = list === "deleted" ? prospect.deleted_at : prospect.archived_at;
          const by = list === "deleted" ? prospect.deleted_by_name : prospect.archived_by_name;
          return <span className="whitespace-nowrap">{at ? formatInstantDay(at) : "—"}{by ? `, ${by}` : ""}</span>;
        },
      } as ColumnDef<Prospect, unknown>]),
    { id: "brand", accessorFn: (prospect) => prospect.brand_name || "—", meta: { label: "Brand", hideable: true }, header: "Brand", enableSorting: false },
    {
      id: "stage", meta: { label: "Stage", hideable: true }, header: "Stage", enableSorting: false,
      cell: ({ row: { original: prospect } }) => <StageBadge slug={prospect.stage} stages={stages} />,
    },
    { id: "assignee", accessorFn: (prospect) => prospect.assignee_name ?? "Unassigned", meta: { label: "Assignee", hideable: true }, header: "Assignee", enableSorting: false },
    {
      id: "source", meta: { label: "Source", hideable: true, hiddenBelow: WIDE }, header: "Source", enableSorting: false,
      accessorFn: (prospect) => options?.sources.find((source) => source.slug === prospect.source)?.name ?? prospect.source ?? "—",
    },
    { id: "subject", accessorFn: (prospect) => prospect.subject || "—", meta: { label: "Subject", hideable: true, hiddenBelow: WIDE }, header: "Subject", enableSorting: false },
    {
      id: "next_follow_up", accessorFn: (prospect) => prospect.next_follow_up?.due_on ?? "", meta: { label: "Next follow-up", hideable: true }, header: "Next follow-up",
      cell: ({ row: { original: prospect } }) => <NextFollowUp prospect={prospect} />,
    },
    {
      id: "last_activity_at", accessorFn: (prospect) => prospect.last_activity_at ?? "", meta: { label: "Last activity", hideable: true, hiddenBelow: WIDE }, header: "Last activity",
      cell: ({ row: { original: prospect } }) => <span className="whitespace-nowrap">{prospect.last_activity_at ? formatExact(prospect.last_activity_at) : "—"}</span>,
    },
    {
      id: "created_at", accessorFn: (prospect) => prospect.created_at, meta: { label: "Created", hideable: true, hiddenBelow: WIDE }, header: "Created",
      cell: ({ row: { original: prospect } }) => <span className="whitespace-nowrap">{formatInstantDay(prospect.created_at)}</span>,
    },
    {
      id: "actions", header: "Actions", enableSorting: false, meta: { label: "Actions", stickyEnd: true },
      cell: ({ row }) => <ViewButton onClick={() => void navigate(`/crm/leads/${row.original.id}`)} />,
    },
  ], [stages, options, navigate, list, work]);

  const filtered = Boolean(values.search || Object.values(drawerValues).some(Boolean));
  const empty = lookup === null && !filtered && prospects.currentData?.count === 0 && pillOf(values) === "open";
  const sorting = sortingOf(values.sort);
  const emptyState = (
    <EmptyState icon={Contact} title={LISTS[list].empty}
      description={list !== "all" ? "Nothing here at the moment." : canManage ? "Add the first lead: a teacher you are talking to." : "Leads assigned to you show here."}
      action={canManage && list === "all" ? <ProspectEditor onCreated={(created) => void navigate(`/crm/leads/${created}`)} /> : undefined} />
  );
  // a card may be dragged by a crm.manage holder who may manage it: at scope all any, at own only their own
  const canDrag = (prospect: Prospect) => manageAll || (canManage && prospect.assignee === me?.id);
  const boardTotal = boardCounts && Object.values(boardCounts.stages).reduce((sum, count) => sum + count, 0);

  return (
    <section className="container min-w-0">
      <PageHeader title={LISTS[list].title} />
      <LeadListChips />
      {!board && list === "all" && <div className="mt-4">
        <StatusPills aria-label="Lead views" selectedStage={lookup !== null ? "" : pillOf(values)}
          onStageChange={(value) => {
            const pill = pills.find((candidate) => candidate.value === value);
            if (!pill) return;
            clearLookup();
            apply(pill.filter);
          }}
          stages={pills.map(({ value, name, count }) => ({ value, name, count }))} />
      </div>}

      <div className="flex flex-col h-full">
        <ListToolbar aria-label="Search leads" placeholder="Name or brand; a phone or email: press Enter"
          value={lookup ?? values.search} onSearch={(text) => void search(text)}
          searchAsYouType={maySearchAsYouType}
          actions={canManage && <ProspectEditor onCreated={(created) => void navigate(`/crm/leads/${created}`)} />}
          filter={(
            <>
              <FilterDrawer groups={filterGroups} values={drawerValues} onApply={apply} count={board ? (lookup !== null ? rows.length : boardTotal) : prospects.currentData?.count} />
              {list === "all" && <ViewToggle board={board}
                onChange={(next) => apply(next ? { view: "board", stage: "", include_closed: "" } : { view: "" })} />}
            </>
          )} />
        {lookup !== null && (
          <div role="status" className="mb-3 flex flex-wrap items-center gap-2 rounded-lg border border-blue-200 bg-blue-50 px-3 py-2 text-sm text-blue-700">
            <Contact className="h-4 w-4" aria-hidden="true" />
            <span>{lookupState.isLoading ? "Looking up the exact phone number or email…" : "Exact match on a phone number or email, among the leads you may see."}</span>
            <Button variant="ghost" size="sm" className="ms-auto h-7 space-x-1" onClick={clearLookup}>
              <X className="h-3.5 w-3.5" aria-hidden="true" /><span>Clear</span>
            </Button>
            <div className="basis-full"><FormError message={lookupError ? crmErrorText(lookupError) : null} /></div>
          </div>
        )}
        {board ? (
          <ProspectsBoard key={JSON.stringify(boardFilters)} stages={stages ?? []} filters={boardFilters} counts={boardCounts}
            found={lookup !== null ? found ?? [] : null} canDrag={canDrag}
            empty={lookup === null && !filtered ? emptyState : undefined} />
        ) : empty ? emptyState : (
          <CrmDataTable label="Leads" noun="leads" data={rows} columns={columns} getRowId={(prospect) => prospect.id}
            selectable={canSelect} canSelect={(prospect) => listActions || assignable(prospect)} rowLabel={(prospect) => prospect.name} selection={selection} onSelectionChange={setSelection}
            sorting={sorting}
            onSortingChange={(next) => {
              const first = next[0];
              apply({ sort: first && SORTABLE[first.id] ? `${first.desc ? "-" : ""}${SORTABLE[first.id]}` : "" });
            }}
            loading={lookup !== null ? found === null && !lookupError : !prospects.currentData && !prospects.isError}
            fetching={lookup !== null ? lookupState.isLoading : prospects.isFetching}
            error={lookup === null && prospects.isError && <QueryError title="Could not load leads" error={prospects.error} retry={prospects.refetch} />}
            count={lookup !== null ? rows.length : prospects.currentData?.count}
            page={lookup !== null ? 1 : page} onPage={setPage}
            hasPrevious={lookup === null && Boolean(prospects.currentData?.previous)}
            hasNext={lookup === null && Boolean(prospects.currentData?.next)} />
        )}
      </div>

      {!board && (
        <SelectionBar count={selectedRows.length} noun={["lead", "leads"]} onClear={() => setSelection({})}>
          {bulk.assign && <AssignDialog bulk prospects={chosen} onDone={() => setSelection({})} />}
          {bulk.archive && <ListActionButton bar action="archive" prospects={selectedRows} onDone={() => setSelection({})} />}
          {bulk.unarchive && <ListActionButton bar action="unarchive" prospects={selectedRows} onDone={() => setSelection({})} />}
          {bulk.delete && <ListActionButton bar action="delete" prospects={selectedRows} onDone={() => setSelection({})} />}
          {bulk.restore && <ListActionButton bar action="restore" prospects={selectedRows} onDone={() => setSelection({})} />}
          {bulk.purge && <ListActionButton bar action="purge" prospects={selectedRows} onDone={() => setSelection({})} />}
        </SelectionBar>
      )}
    </section>
  );
}
