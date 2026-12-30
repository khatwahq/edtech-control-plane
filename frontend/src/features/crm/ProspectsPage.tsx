import { Contact, X } from "lucide-react";
import { useNavigate } from "react-router";

import { FilterDrawer, type FilterGroup } from "@/components/crm/FilterDrawer";
import { ListToolbar } from "@/components/crm/ListToolbar";
import { PageHeader } from "@/components/crm/PageHeader";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { FormError } from "@/components/ui/field";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { useFilterSet } from "@/lib/useFilterSet";

import { crmErrorText } from "./codes";
import { type Prospect, type ProspectFilters, useGetAssigneesQuery, useGetCrmOptionsQuery, useGetProspectCountsQuery } from "./crmApi";
import { maySearchAsYouType } from "./format";
import { LeadsList } from "./leads/LeadsList";
import { LEAD_FILTERS, type LeadValues, askedOf } from "./leads/leadViews";
import { useLeadLookup } from "./leads/useLeadLookup";
import { ProspectsBoard, ViewToggle } from "./ProspectsBoard";
import { ProspectEditor } from "./ProspectForm";

type DrawerField = "assignee" | "source" | "subject" | "next" | "lost_reason" | "created_from" | "created_to" | "activity_from" | "activity_to";

/** A drawer filter's choices: the active rows of a pipeline list, plus the one the URL already names. */
function offered(rows: { slug: string; name: string; is_active: boolean }[] | undefined, chosen: string | undefined): [string, string][] {
  return (rows ?? []).filter((row) => row.is_active || row.slug === chosen).map((row) => [row.slug, row.name]);
}

/** `?view=board`: the leads as cards in their stages (PR C4). Its columns are the stages, so it has no stage filter. */
function LeadsAsBoard({ values, apply }: { values: LeadValues; apply: ReturnType<typeof useFilterSet<keyof LeadValues>>["apply"] }) {
  const me = useMe();
  const navigate = useNavigate();
  const canManage = hasPermission(me, "crm.manage");
  const manageAll = hasPermission(me, "crm.manage", "all");
  const canAssign = hasPermission(me, "crm.assign", "all");
  const readsAll = hasPermission(me, "crm.view", "all") || manageAll;
  const options = useGetCrmOptionsQuery().currentData;
  const people = useGetAssigneesQuery(undefined, { skip: !readsAll && !canAssign }).currentData?.results;
  const { lookup, found, error, loading, submit, clear } = useLeadLookup(values.search, (search) => apply({ search }));

  const filters: ProspectFilters = { ...askedOf(values), stage: "", include_closed: "", never_contacted: "", priority: "" };
  const counts = useGetProspectCountsQuery({ ...filters, sort: "", board: "true" }, { skip: lookup !== null }).currentData;
  const total = counts && Object.values(counts.stages).reduce((sum, count) => sum + count, 0);
  const groups: FilterGroup<DrawerField>[] = [
    { title: "Pipeline", fields: [{ name: "lost_reason", label: "Lost reason", placeholder: "Any reason", options: offered(options?.lost_reasons, values.lost_reason) }] },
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
        { name: "next", label: "Next follow-up", placeholder: "Any", options: [["none", "No next step"], ["upcoming", "Upcoming"], ["due", "Due"], ["today", "Today"], ["overdue", "Overdue"]] },
        { name: "created_from", to: "created_to", label: "Created between", kind: "daterange" },
        { name: "activity_from", to: "activity_to", label: "Last activity between", kind: "daterange" },
      ],
    },
  ];
  const drawer = Object.fromEntries(groups.flatMap((group) => group.fields)
    .flatMap((field) => ("to" in field ? [field.name, field.to] : [field.name]))
    .map((name) => [name, values[name]])) as Record<DrawerField, string>;
  const filtered = Boolean(values.search || Object.values(drawer).some(Boolean));
  const create = canManage && <ProspectEditor onCreated={(id) => void navigate(`/crm/leads/${id}`)} />;
  // a card may be dragged by a crm.manage holder who may manage it: at scope all any, at own only their own
  const canDrag = (prospect: Prospect) => manageAll || (canManage && prospect.assignee === me?.id);

  return (
    <section className="container min-w-0">
      <PageHeader title="Leads" />
      <div className="flex flex-col h-full">
        <ListToolbar aria-label="Search leads" placeholder="Name or brand; a phone or email: press Enter"
          value={lookup ?? values.search} onSearch={(text) => void submit(text)} searchAsYouType={maySearchAsYouType} actions={create}
          filter={(
            <>
              <FilterDrawer groups={groups} values={drawer} onApply={apply} count={lookup !== null ? found?.length ?? 0 : total} />
              <ViewToggle board onChange={(board) => { if (!board) apply({ view: "" }); }} />
            </>
          )} />
        {lookup !== null && (
          <div role="status" className="mb-3 flex flex-wrap items-center gap-2 rounded-lg border border-blue-200 bg-blue-50 px-3 py-2 text-sm text-blue-700">
            <Contact className="h-4 w-4" aria-hidden="true" />
            <span>{loading ? "Looking up the exact phone number or email…" : "Exact match on a phone number or email, among the leads you may see."}</span>
            <Button variant="ghost" size="sm" className="ms-auto h-7 space-x-1" onClick={clear}>
              <X className="h-3.5 w-3.5" aria-hidden="true" /><span>Clear</span>
            </Button>
            <div className="basis-full"><FormError message={error ? crmErrorText(error) : null} /></div>
          </div>
        )}
        <ProspectsBoard key={JSON.stringify(filters)} stages={options?.stages ?? []} filters={filters} counts={counts}
          found={lookup !== null ? found ?? [] : null} canDrag={canDrag}
          empty={lookup === null && !filtered ? (
            <EmptyState icon={Contact} title="No leads yet" action={create || undefined}
              description={canManage ? "Add the first lead: a teacher you are talking to." : "Leads assigned to you show here."} />
          ) : undefined} />
      </div>
    </section>
  );
}

/**
 * The leads (`/crm/leads`; docs/design/crm.md §6, §7 and §12): the list of board 70, or `?view=board`. The filters are in
 * the address, so a view can be shared; a phone number or an email address never is (it goes through the POST lookup).
 */
export function ProspectsPage() {
  const { values, page, apply, setPage } = useFilterSet(LEAD_FILTERS);
  return values.view === "board" ? <LeadsAsBoard values={values} apply={apply} /> : <LeadsList values={values} page={page} apply={apply} setPage={setPage} />;
}
