import { File, LayoutGrid } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate } from "react-router";

import { ListHeader } from "@/components/layout/PageHeader";
import { Button } from "@/components/ui/button";
import { FormError } from "@/components/ui/field";
import { SelectField } from "@/components/ui/select-field";
import { Tooltip, TooltipProvider } from "@/components/ui/tooltip";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { ClientsEmpty, ClientsError, DownloadIcon, SearchBox, SoonButton, StatusTabs } from "@/features/fleet/ClientsBoard";
import { describeApiError } from "@/lib/api/errorMessages";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { crmErrorText } from "../codes";
import {
  type Prospect, type ProspectFilters, useGetAssigneesQuery, useGetCrmOptionsQuery, useGetProspectCountsQuery, useGetProspectQuery, useGetProspectsQuery,
} from "../crmApi";
import { useGetFollowUpRemindersQuery } from "../followUpsApi";
import { maySearchAsYouType } from "../format";
import { ProspectEditor } from "../ProspectForm";
import { LeadColumnsMenu, LeadFilterMenu } from "./LeadMenus";
import { AssignLeads, MoveLeads } from "./LeadsBulk";
import { LogSheet } from "./LogSheet";
import { LeadsFooter, LeadsTable } from "./LeadsTable";
import { ALL_LEAD_COLUMNS, DEFAULT_SORT } from "./leadColumns";
import { LEAD_VIEWS, type LeadFilter, type LeadValues, type LeadView, MENU_FILTERS, type MenuValues, activeMenu, askedOf, viewFilter, viewOf } from "./leadViews";
import { useLeadLookup } from "./useLeadLookup";
import { useShownContacts } from "./useShownContacts";

const TAB = "me-[22px] inline-flex h-10 items-center gap-1.5 whitespace-nowrap border-b-2 text-[13.5px]";

/** The three pages of the leads: this list, the follow-ups due, and what was done. */
function LeadTabs() {
  const tx = useBoardText();
  const due = useGetFollowUpRemindersQuery(undefined).currentData?.attention;
  return (
    <nav aria-label={tx("Leads pages")} className="flex border-b border-line">
      <Link to="/crm/leads" aria-current="page" className={`${TAB} -mb-px border-primary font-semibold text-t1`}>{tx("All leads")}</Link>
      <Link to="/crm/follow-ups" className={`${TAB} -mb-px border-transparent font-medium text-t3 hover:text-t1`}>{tx("Today · control")}{due ? <span dir="ltr" className="font-mono text-[11px] text-bad">{due}</span> : null}</Link>
      <Tooltip content={tx("Soon")}><span tabIndex={0} aria-disabled="true" className={`${TAB} -mb-px cursor-not-allowed border-transparent font-medium text-t3`}>{tx("Activity")}</span></Tooltip>
    </nav>
  );
}

/** The action's sheet needs the whole lead (its version, which contacts it has): asked for when the button is pressed. */
function LogLead({ lead, onClose, onNext }: { lead: Prospect; onClose: () => void; onNext?: () => void }) {
  const tx = useBoardText();
  const query = useGetProspectQuery(lead.id);
  if (query.isError) return <FormError message={tx(crmErrorText(query.error))} />;
  return query.currentData ? <LogSheet prospect={query.currentData} onClose={onClose} onNext={onNext} /> : null;
}

const pick = (values: LeadValues) => Object.fromEntries(MENU_FILTERS.map((name) => [name, values[name]])) as MenuValues;

export function LeadsList({ values, page, apply, setPage }: {
  values: LeadValues; page: number; apply: (next: Partial<Record<LeadFilter, string>>) => void; setPage: (page: number) => void;
}) {
  const me = useMe();
  const tx = useBoardText();
  const navigate = useNavigate();
  const canManage = hasPermission(me, "crm.manage");
  const manageAll = hasPermission(me, "crm.manage", "all");
  const canAssign = hasPermission(me, "crm.assign", "all");
  const readsAll = hasPermission(me, "crm.view", "all") || manageAll;
  const options = useGetCrmOptionsQuery().currentData;
  const people = useGetAssigneesQuery(undefined, { skip: !readsAll && !canAssign }).currentData?.results;
  const { shown, show } = useShownContacts();
  const { lookup, found, error: lookupError, loading: lookingUp, submit, clear } = useLeadLookup(values.search, (search) => apply({ search }));
  // the leads after the one being logged, as the list stood when the sheet opened: saving moves rows, the order of work stays
  const [queue, setQueue] = useState<Prospect[]>([]);
  const logging = queue[0];

  const sort = values.sort || DEFAULT_SORT;
  const asked = askedOf(values);
  const list = useGetProspectsQuery({ ...asked, sort, page } as ProspectFilters, { skip: lookup !== null });
  // the views' own filters do not change their counts: each count says what its view would show
  const counts = useGetProspectCountsQuery({ ...asked, stage: "", next: "", never_contacted: "", include_closed: "", sort: "", assignee: values.assignee === "me" ? "" : values.assignee } as ProspectFilters).currentData;

  const rows = useMemo(() => (lookup !== null ? found ?? (lookupError ? [] : undefined) : list.currentData?.results), [lookup, found, lookupError, list.currentData]);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const listKey = JSON.stringify([asked, page, lookup]);
  useEffect(() => setPicked(new Set()), [listKey]);
  const works = (lead: Prospect) => lead.stage !== "lost" && (manageAll || (canManage && lead.assignee === me?.id));
  const selectable = (lead: Prospect) => lead.stage !== "lost" && (canAssign || works(lead)); // a lost lead only reopens
  const chosen = (rows ?? []).filter((lead) => picked.has(lead.id) && selectable(lead));
  const hidden = values.hide.split(",");
  const columns = ALL_LEAD_COLUMNS.filter((id) => !hidden.includes(id));

  const view = viewOf(values);
  const filtered = Boolean(values.search || values.stage || (values.assignee && values.assignee !== "me") || activeMenu(pick(values)));
  const none = lookup === null && list.currentData?.count === 0;
  const create = canManage && <ProspectEditor onCreated={(id) => void navigate(`/crm/leads/${encodeURIComponent(id)}`)} />;
  const stages = options?.stages;
  const owners = readsAll
    ? [{ value: "me", label: tx("Me") }, { value: "unassigned", label: tx("Unassigned") }, ...(people ?? []).filter(({ id }) => id !== me?.id).map(({ id, name }) => ({ value: id, label: name }))]
    : [{ value: "me", label: tx("Me") }];

  return (
    <TooltipProvider>
    <section className="flex min-w-0 flex-col gap-4">
      <ListHeader title={tx("Leads")} count={counts?.open} actions={<>
        {canManage && <SoonButton><DownloadIcon />{tx("Import")}</SoonButton>}
        <SoonButton><File aria-hidden="true" strokeWidth={1.75} className="size-3.5" />{tx("Export Excel")}</SoonButton>
        {create}
      </>} className="max-md:[&>div]:ms-0 max-md:[&>div]:flex-wrap" />
      <LeadTabs />
      <div className="flex flex-wrap items-center gap-2">
        <div className="max-w-full overflow-x-auto [scrollbar-width:none]">
          <StatusTabs label={tx("Lead views")} value={lookup !== null ? "" : view} dim={lookup !== null}
            tabs={LEAD_VIEWS.map(({ value, name, count }) => ({ value, name: tx(name), count: counts?.[count] as number | undefined }))}
            onChange={(next) => { clear(); apply(viewFilter(next as LeadView, values)); }} />
        </div>
        <div className="ms-auto flex flex-wrap items-center gap-2 max-md:ms-0 max-md:w-full">
          <SearchBox label={tx("Search leads")} placeholder={tx("Name, brand, phone, email")} value={lookup ?? values.search} onSearch={(text) => void submit(text)} mayType={maySearchAsYouType} className="w-[250px] max-md:w-full" />
          <SelectField aria-label={tx("Stage")} value={values.stage} onValueChange={(stage) => apply({ stage })} className="h-8 w-[142px] max-md:flex-1"
            options={[{ value: "", label: tx("Stage: all") }, ...(stages ?? []).filter((stage) => stage.is_active || stage.slug === values.stage || (counts?.stages[stage.slug] ?? 0) > 0).map(({ slug, name }) => ({ value: slug, label: tx(name) }))]} />
          <SelectField aria-label={tx("Owner · section")} value={values.assignee} onValueChange={(assignee) => apply({ assignee })} className="h-8 w-[142px] max-md:flex-1"
            options={[{ value: "", label: tx("Owner: all") }, ...owners]} />
          <LeadFilterMenu values={pick(values)} options={options} onApply={(next) => apply({ ...next, never_contacted: "" })} />
          <span className="contents max-md:hidden"><LeadColumnsMenu shown={columns} onShown={(next) => apply({ hide: ALL_LEAD_COLUMNS.filter((id) => !next.includes(id)).join(",") })} /></span>
          <Button type="button" variant="secondary" size="icon" className="size-7" aria-label={tx("Show as a board")} title={tx("Show as a board")} onClick={() => apply({ view: "board", stage: "", include_closed: "", never_contacted: "" })}><LayoutGrid aria-hidden="true" strokeWidth={1.75} className="size-3.5" /></Button>
        </div>
      </div>

      {lookup !== null && (
        <div role="status" className="flex flex-wrap items-center gap-2 rounded-lg bg-blue-tint px-3 py-2 text-[12.5px] text-t2">
          <span>{tx(lookingUp ? "Looking for this number or email…" : "Only a lead with exactly this phone number or email is shown.")}</span>
          <Button type="button" variant="ghost" size="compact" className="ms-auto" onClick={clear}>{tx("Clear the search")}</Button>
          {lookupError ? <div className="basis-full"><FormError message={tx(crmErrorText(lookupError))} /></div> : null}
        </div>
      )}
      {lookup === null && list.isError && <ClientsError title={tx("We could not load the leads")} detail={tx(describeApiError(list.error))} retry={() => void list.refetch()} />}
      {none && !filtered && view === "all"
        ? <ClientsEmpty icon="users" title={tx("No leads yet")} text={tx(canManage ? "Add the first lead: a teacher you are talking to." : "The leads assigned to you show here.")} actions={create} />
        : none || (lookup !== null && found?.length === 0)
          ? <ClientsEmpty icon="search" title={tx("No lead matches")} text={tx("Try another view, or clear the search and the filters.")}
            actions={<Button type="button" variant="secondary" onClick={() => { clear(); apply({ ...Object.fromEntries(MENU_FILTERS.map((name) => [name, ""])), search: "", stage: "", assignee: "", never_contacted: "" }); }}>{tx("Clear all")}</Button>} />
          : (rows || !(lookup === null && list.isError)) && (
            <LeadsTable rows={rows} columns={columns} stages={stages} sources={options?.sources} sort={sort} onSort={(next) => apply({ sort: next === DEFAULT_SORT ? "" : next })}
              dim={lookup === null && list.isFetching && Boolean(rows)} shown={shown} works={works} onShow={(lead, field) => void show(lead, field)} onLog={(lead) => { const from = (rows ?? []).filter(works); setQueue(from.slice(from.findIndex(({ id }) => id === lead.id))); }}
              chosen={canAssign || canManage ? picked : null} selectable={selectable}
              onChoose={(ids, on) => setPicked((current) => { const next = new Set(current); for (const id of ids) { if (on) next.add(id); else next.delete(id); } return next; })}
              footer={<LeadsFooter chosen={chosen.length} count={lookup !== null ? rows?.length : list.currentData?.count} page={lookup !== null ? 1 : page} rows={rows?.length ?? 0}
                hasPrevious={lookup === null && Boolean(list.currentData?.previous)} hasNext={lookup === null && Boolean(list.currentData?.next)} onPage={setPage}
                actions={<>
                  {canAssign && <AssignLeads leads={chosen} onDone={() => setPicked(new Set())} />}
                  {canManage && chosen.every(works) && <MoveLeads leads={chosen} stages={stages} onDone={() => setPicked(new Set())} />}
                  <SoonButton size="compact"><DownloadIcon />{tx("Export")}</SoonButton>
                </>} />} />
          )}
      {logging && <LogLead key={logging.id} lead={logging} onClose={() => setQueue([])} onNext={queue.length > 1 ? () => setQueue(queue.slice(1)) : undefined} />}
    </section>
    </TooltipProvider>
  );
}
