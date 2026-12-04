import type { RowSelectionState } from "@tanstack/react-table";
import { Building2 } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";

import { Badge, Day } from "@/components/ui/badge";
import { ConfirmAction } from "@/components/ui/confirm-action";
import { type ColumnDef, DataTable, SelectionBar } from "@/components/ui/data-table";
import { EmptyState } from "@/components/ui/empty-state";
import { Pager } from "@/components/ui/pager";
import { QueryError } from "@/components/ui/query-error";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/ui/select";
import { Sheet, SheetContent, SheetDescription, SheetTitle } from "@/components/ui/sheet";
import { TableSkeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { StatusTabs } from "@/components/ui/status-tabs";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { FilterPopover, SearchBox } from "@/components/ui/toolbar";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { useFilterSet } from "@/lib/useFilterSet";
import { useUrlFilter } from "@/lib/useUrlFilters";

import { BulkArchive } from "./BulkArchive";
import { ClientEditor } from "./ClientForm";
import { Contacts } from "./Contacts";
import { EligibilityBadge, PinSection } from "./ReleaseLinks";
import { type Client, type ClientFilters, useArchiveClientMutation, useGetClientQuery, useGetClientsQuery } from "./fleetApi";
import { CLIENT_STATUS_LABELS, ELIGIBILITY_TEXT, KIND_LABELS, POLICY_LABELS, STAGE_LABELS, labelOf, options } from "./labels";

const FILTERS = ["search", "stage", "status", "support_policy", "kind"] as const;
type Values = Record<(typeof FILTERS)[number], string>;

/** The status tabs: each one is a stage or a status, as the API filters them. "All" is the server's default list. */
const TABS = [
  { value: "all", label: "All", filter: { stage: "", status: "" } },
  { value: "uat", label: "UAT", filter: { stage: "uat", status: "" } },
  { value: "live", label: "Live", filter: { stage: "live", status: "" } },
  { value: "suspended", label: "Suspended", filter: { stage: "", status: "suspended" } },
  { value: "archived", label: "Archived", filter: { stage: "", status: "archived" } },
] as const;

function tabOf({ stage, status }: Values): string {
  return TABS.find((tab) => tab.filter.stage === stage && tab.filter.status === status)?.value ?? "";
}

function statusTone(status: string) {
  return status === "active" ? "success" : status === "suspended" ? "warning" : "muted";
}

/** One tab's count: the same search and filters, one row (the server's `count`). */
function useTabCount(values: Values, filter: { stage: string; status: string }) {
  const args: ClientFilters = { ...values, ...filter, page: 1, page_size: 1 };
  return useGetClientsQuery(args).currentData?.count;
}

function Detail({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="grid grid-cols-3 gap-2 py-2">
      <dt className="text-ink-muted">{label}</dt>
      <dd className="col-span-2 break-words text-ink">{children}</dd>
    </div>
  );
}

function ClientSheet({ id, canManage, close, returnFocus }: { id: string; canManage: boolean; close: () => void; returnFocus: () => void }) {
  const { currentData: client, error, refetch } = useGetClientQuery(id);
  const [archive] = useArchiveClientMutation();
  // Every section stays mounted (the inactive ones hidden), so a choice or a form in progress survives a tab switch.
  const [section, setSection] = useState("details");
  return (
    <Sheet open onOpenChange={(open) => { if (!open) close(); }}>
      <SheetContent onCloseAutoFocus={(event) => { event.preventDefault(); returnFocus(); }}>
        <div className="border-b border-border bg-surface-soft px-6 pb-4 pt-6">
          <SheetTitle className="break-words pe-8 text-h3">{client?.name ?? "Client details"}</SheetTitle>
          <SheetDescription className="text-ink-muted-on-soft">{client ? `${labelOf(KIND_LABELS, client.kind)} · ${client.slug}` : "Client details"}</SheetDescription>
          {client && (
            <div className="mt-3 flex flex-wrap items-center gap-2">
              <Badge tone="info">{labelOf(STAGE_LABELS, client.stage)}</Badge>
              <Badge tone={statusTone(client.status)}>{labelOf(CLIENT_STATUS_LABELS, client.status)}</Badge>
              {canManage && (
                <div className="ms-auto flex flex-wrap gap-2">
                  {client.status !== "archived" && <ClientEditor client={client} />}
                  {client.status === "archived" ? (
                    <ConfirmAction
                      trigger="Restore" title={`Restore ${client.name}?`} confirmLabel="Restore client" success="Client restored."
                      description={<p>The client comes back as active, with its servers and contacts as they were.</p>}
                      version={client.version} run={(version) => archive({ id: client.id, version, restore: true })}
                    />
                  ) : (
                    <ConfirmAction
                      trigger="Archive" danger title={`Archive ${client.name}?`} confirmLabel="Archive client" success="Client archived."
                      description={<>
                        <p>An archived client is kept for history and hidden from the default list. Nothing is deleted, and it can be restored.</p>
                        <p>Its servers stay assigned; no server can be newly assigned to it while it is archived.</p>
                      </>}
                      version={client.version} run={(version) => archive({ id: client.id, version })}
                    />
                  )}
                </div>
              )}
            </div>
          )}
        </div>
        <div className="px-6 pb-6">
          {error ? <div className="pt-6"><QueryError title="Could not load this client" error={error} retry={refetch} /></div>
            : !client ? <div className="pt-6"><Spinner /></div> : (
            <Tabs value={section} onValueChange={setSection} className="pt-2">
              <TabsList aria-label="Client sections">
                <TabsTrigger value="details">Details</TabsTrigger>
                <TabsTrigger value="contacts">
                  Contacts
                  <span className="rounded-full bg-surface-soft px-1.5 text-caption text-ink-muted-on-soft">{client.contacts.length}</span>
                </TabsTrigger>
                <TabsTrigger value="releases">Releases</TabsTrigger>
              </TabsList>
              <TabsContent value="details" forceMount hidden={section !== "details"} className="space-y-4">
                <dl className="divide-y divide-border text-label">
                  <Detail label="Stage">{labelOf(STAGE_LABELS, client.stage)}</Detail>
                  <Detail label="Status"><Badge tone={statusTone(client.status)}>{labelOf(CLIENT_STATUS_LABELS, client.status)}</Badge></Detail>
                  <Detail label="Support policy">{labelOf(POLICY_LABELS, client.support_policy)}</Detail>
                  <Detail label="Support until"><Day value={client.support_until} /></Detail>
                  <Detail label="Contract"><Day value={client.contract_start} /> – <Day value={client.contract_end} /></Detail>
                  <Detail label="Notes"><span className="whitespace-pre-wrap">{client.notes || "—"}</span></Detail>
                  <Detail label="Updates"><EligibilityBadge eligibility={client.update_eligibility} /></Detail>
                  <Detail label="Version">{client.version}</Detail>
                </dl>
                <p className="text-caption text-ink-muted">Shown only: nothing enforces update eligibility yet.</p>
                {client.stage === "live" && client.status === "active" && (
                  <p role="note" className="rounded-control border border-info bg-info-soft p-3 text-label text-ink">
                    This client is live: its servers cannot be unassigned, decommissioned or archived until the client is
                    suspended or archived.
                  </p>
                )}
              </TabsContent>
              <TabsContent value="contacts" forceMount hidden={section !== "contacts"}><Contacts client={client} canManage={canManage} /></TabsContent>
              <TabsContent value="releases" forceMount hidden={section !== "releases"}><PinSection client={client} canManage={canManage} /></TabsContent>
            </Tabs>
          )}
        </div>
      </SheetContent>
    </Sheet>
  );
}

/**
 * Clients (decision 17): status tabs with the server's counts, instant search and a Filter popover (all in the URL),
 * a sortable table with column choice and row selection, and a side sheet with details, contacts and releases.
 */
export function ClientsPage() {
  const me = useMe();
  const canManage = hasPermission(me, "clients.manage");
  const { values, page, apply, setPage } = useFilterSet(FILTERS);
  const [selected, setSelected] = useUrlFilter("client", "");
  const clients = useGetClientsQuery({ ...values, page });
  const opener = useRef<HTMLButtonElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const openClient = useRef(setSelected); // the columns are made once; they call the latest setter
  openClient.current = setSelected;
  const rows: Client[] = useMemo(
    () => (Array.isArray(clients.currentData?.results) ? clients.currentData.results : []), [clients.currentData]);
  const filtered = FILTERS.some((name) => values[name]);
  const set = (next: Partial<Values>) => apply({ ...values, ...next });

  // Selection belongs to the rows on screen: a new page, filter or tab starts with nothing selected.
  const [selection, setSelection] = useState<RowSelectionState>({});
  const listKey = JSON.stringify([values, page]);
  useEffect(() => setSelection({}), [listKey]);
  const chosen = rows.filter((client) => selection[client.id]);

  const counts = {
    all: useTabCount(values, TABS[0].filter),
    uat: useTabCount(values, TABS[1].filter),
    live: useTabCount(values, TABS[2].filter),
    suspended: useTabCount(values, TABS[3].filter),
    archived: useTabCount(values, TABS[4].filter),
  };

  const columns = useMemo<ColumnDef<Client, unknown>[]>(() => [
    {
      id: "name", accessorFn: (client) => client.name.toLowerCase(), meta: { label: "Name" },
      header: "Name",
      cell: ({ row: { original: client } }) => (
        <>
          <button type="button" className="text-start font-medium text-primary hover:underline" onClick={(event) => {
            opener.current = event.currentTarget;
            openClient.current(client.id);
          }}>{client.name}</button>
          <span className="block text-caption text-ink-muted">{client.slug}</span>
        </>
      ),
    },
    { id: "kind", accessorFn: (client) => labelOf(KIND_LABELS, client.kind), meta: { label: "Kind", hideable: true }, header: "Kind" },
    { id: "stage", accessorFn: (client) => labelOf(STAGE_LABELS, client.stage), meta: { label: "Stage", hideable: true }, header: "Stage" },
    {
      id: "status", accessorFn: (client) => client.status, meta: { label: "Status", hideable: true }, header: "Status",
      cell: ({ row: { original: client } }) => <Badge tone={statusTone(client.status)}>{labelOf(CLIENT_STATUS_LABELS, client.status)}</Badge>,
    },
    { id: "policy", accessorFn: (client) => labelOf(POLICY_LABELS, client.support_policy), meta: { label: "Support policy", hideable: true }, header: "Support policy" },
    {
      id: "updates", accessorFn: (client) => (client.update_eligibility?.allowed ? 1 : 0), meta: { label: "Updates", hideable: true }, header: "Updates",
      cell: ({ row: { original: client } }) => (
        <>
          <Badge tone={client.update_eligibility?.allowed ? "success" : "warning"}>{client.update_eligibility?.allowed ? "Allowed" : "No updates"}</Badge>
          <span className="sr-only">{ELIGIBILITY_TEXT[client.update_eligibility?.reason] ?? ""}</span>
        </>
      ),
    },
    {
      id: "contract_end", accessorFn: (client) => client.contract_end ?? "", meta: { label: "Contract end", hideable: true }, header: "Contract end",
      cell: ({ row: { original: client } }) => <Day value={client.contract_end} />,
    },
  ], []);

  const activeFilters = [values.kind, values.support_policy].filter(Boolean).length;
  const archivedTab = values.status === "archived";

  return (
    <section className="space-y-5">
      <header className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 ref={heading} tabIndex={-1} className="text-h3 font-semibold text-ink">Clients</h1>
          <p className="text-label text-ink-muted-on-soft">Every school or institute the panel runs, with its contract and support.</p>
        </div>
        {canManage && <ClientEditor />}
      </header>

      <StatusTabs label="Client status" value={tabOf(values)} onChange={(value) => {
        const tab = TABS.find((candidate) => candidate.value === value);
        if (tab) set(tab.filter);
      }} tabs={TABS.map((tab) => ({ value: tab.value, label: tab.label, count: counts[tab.value] }))} />

      <DataTable
        label="Clients"
        data={rows}
        columns={columns}
        getRowId={(client) => client.id}
        selectable={canManage}
        rowLabel={(client) => client.name}
        selection={selection}
        onSelectionChange={setSelection}
        toolbar={<>
          <SearchBox label="Search clients" placeholder="Client name or slug" value={values.search} onSearch={(search) => set({ search })} />
          <FilterPopover active={activeFilters} onReset={() => set({ kind: "", support_policy: "" })}>
            {([["kind", "Kind", KIND_LABELS, "Any kind"], ["support_policy", "Support policy", POLICY_LABELS, "Any policy"]] as const).map(
              ([name, label, labels, any]) => (
                <div key={name} className="space-y-1.5">
                  <span id={`filter-${name}`} className="block text-label font-medium text-ink">{label}</span>
                  <Select name={name} value={values[name] || "any"} onValueChange={(value) => set({ [name]: value === "any" ? "" : value })}>
                    <SelectTrigger aria-labelledby={`filter-${name}`}><SelectValue /></SelectTrigger>
                    <SelectContent>
                      <SelectItem value="any">{any}</SelectItem>
                      {options(labels as Record<string, string>).map(([value, text]) => <SelectItem key={value} value={value}>{text}</SelectItem>)}
                    </SelectContent>
                  </Select>
                </div>
              ),
            )}
          </FilterPopover>
        </>}
        empty={clients.isError ? <QueryError title="Could not load clients" error={clients.error} retry={clients.refetch} />
          : !clients.currentData ? <TableSkeleton label="Loading clients" />
          : <EmptyState icon={Building2} title={filtered ? "No matching clients" : "No clients yet"} />}
      />
      {clients.currentData && rows.length > 0 && (
        <Pager label="Client pages" page={page} count={clients.currentData.count} onPage={setPage}
          hasPrevious={Boolean(clients.currentData.previous)} hasNext={Boolean(clients.currentData.next)} />
      )}

      {canManage && (
        <SelectionBar count={chosen.length} onClear={() => setSelection({})}>
          <BulkArchive clients={chosen.filter((client) => (client.status === "archived") === archivedTab)} restore={archivedTab}
            onDone={() => setSelection({})} />
        </SelectionBar>
      )}

      {selected && <ClientSheet key={selected} id={selected} canManage={canManage} close={() => setSelected("")}
        returnFocus={() => (opener.current?.isConnected ? opener.current : heading.current)?.focus()} />}
    </section>
  );
}
