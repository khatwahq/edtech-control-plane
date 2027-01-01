import { Table2 } from "lucide-react";
import { useNavigate } from "react-router";

import { ListHeader } from "@/components/layout/PageHeader";
import { Button } from "@/components/ui/button";
import { FormError } from "@/components/ui/field";
import { SelectField } from "@/components/ui/select-field";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { ClientsEmpty, SearchBox } from "@/features/fleet/ClientsBoard";
import { useFilterSet } from "@/lib/useFilterSet";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { crmErrorText } from "./codes";
import { type Prospect, type ProspectFilters, useGetAssigneesQuery, useGetCrmOptionsQuery, useGetProspectCountsQuery } from "./crmApi";
import { maySearchAsYouType } from "./format";
import { LeadFilterMenu } from "./leads/LeadMenus";
import { LeadsList } from "./leads/LeadsList";
import { LEAD_FILTERS, type LeadValues, MENU_FILTERS, type MenuValues, activeMenu, askedOf } from "./leads/leadViews";
import { useLeadLookup } from "./leads/useLeadLookup";
import { ProspectsBoard } from "./ProspectsBoard";
import { ProspectEditor } from "./ProspectForm";

const pick = (values: LeadValues) => Object.fromEntries(MENU_FILTERS.map((name) => [name, values[name]])) as MenuValues;

/** `?view=board`: the leads as cards in their stages (PR C4). Its columns are the stages, so it has no stage filter. */
function LeadsAsBoard({ values, apply }: { values: LeadValues; apply: ReturnType<typeof useFilterSet<keyof LeadValues>>["apply"] }) {
  const tx = useBoardText();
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
  const menu = { ...pick(values), priority: "", include_closed: "" };
  const filtered = Boolean(values.search || values.assignee || activeMenu(menu));
  const create = canManage && <ProspectEditor onCreated={(id) => void navigate(`/crm/leads/${encodeURIComponent(id)}`)} />;
  // a card may be dragged by a crm.manage holder who may manage it: at scope all any, at own only their own
  const canDrag = (prospect: Prospect) => manageAll || (canManage && prospect.assignee === me?.id);
  // a person or "unassigned" only at scope all (§7); under own every visible prospect is the caller's
  const owners = readsAll
    ? [{ value: "me", label: tx("Me") }, { value: "unassigned", label: tx("Unassigned") }, ...(people ?? []).filter(({ id }) => id !== me?.id).map(({ id, name }) => ({ value: id, label: name }))]
    : [{ value: "me", label: tx("Me") }];

  return (
    <section className="flex min-w-0 flex-col gap-4">
      <ListHeader title={tx("Leads")} count={total} actions={create} />
      <div className="flex flex-wrap items-center gap-2">
        <div className="ms-auto flex flex-wrap items-center gap-2 max-md:w-full">
          <SearchBox label={tx("Search leads")} placeholder={tx("Name, brand, phone, email")} value={lookup ?? values.search} onSearch={(text) => void submit(text)} mayType={maySearchAsYouType} className="w-[250px] max-md:w-full" />
          <SelectField aria-label={tx("Owner · section")} value={values.assignee} onValueChange={(assignee) => apply({ assignee })} className="h-8 w-[142px] max-md:flex-1"
            options={[{ value: "", label: tx("Owner: all") }, ...owners]} />
          <LeadFilterMenu board values={menu} options={options} onApply={(next) => apply(next)} />
          <Button type="button" variant="secondary" size="icon" className="size-7" aria-label={tx("Show as a list")} title={tx("Show as a list")} onClick={() => apply({ view: "" })}><Table2 aria-hidden="true" strokeWidth={1.75} className="size-3.5" /></Button>
        </div>
      </div>
      {lookup !== null && (
        <div role="status" className="flex flex-wrap items-center gap-2 rounded-lg bg-blue-tint px-3 py-2 text-[12.5px] text-t2">
          <span>{tx(loading ? "Looking for this number or email…" : "Only a lead with exactly this phone number or email is shown.")}</span>
          <Button type="button" variant="ghost" size="compact" className="ms-auto" onClick={clear}>{tx("Clear the search")}</Button>
          {error ? <div className="basis-full"><FormError message={tx(crmErrorText(error))} /></div> : null}
        </div>
      )}
      <ProspectsBoard key={JSON.stringify(filters)} stages={options?.stages ?? []} filters={filters} counts={counts}
        found={lookup !== null ? found ?? [] : null} canDrag={canDrag}
        empty={lookup === null && !filtered ? (
          <ClientsEmpty icon="users" title={tx("No leads yet")} text={tx(canManage ? "Add the first lead: a teacher you are talking to." : "The leads assigned to you show here.")} actions={create || undefined} />
        ) : undefined} />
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
