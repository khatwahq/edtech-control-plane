import { Loader2 } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router";

import { ListHeader } from "@/components/layout/PageHeader";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Day } from "@/components/ui/day";
import { ConfirmAction } from "@/components/ui/confirm-action";
import { QueryError } from "@/components/ui/query-error";
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from "@/components/ui/sheet";
import { Spinner } from "@/components/ui/spinner";
import { TooltipProvider } from "@/components/ui/tooltip";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { businessPath } from "@/features/business/businessApi";
import { ClientDeployments } from "@/features/deployments/ClientDeployments";
import { clientFinanceReaders, crmReaders, deployReaders, serverReaders } from "@/components/layout/navigation";
import { SalesHistoryLink } from "@/features/crm/SalesHistoryLink";
import { clientContractsPath } from "@/features/finance/financeApi";
import { BrandEditNote } from "@/features/onboarding/BrandEditPage";
import { clientBrandPath } from "@/features/onboarding/brandEditApi";
import { ClientPackageSection } from "@/features/packages/ClientPackage";
import { FeaturesFileSection } from "@/features/packages/FeaturesFile";
import { useT } from "@/i18n";
import { describeApiError } from "@/lib/api/errorMessages";
import { useFilterSet } from "@/lib/useFilterSet";
import { usePageThatExists } from "@/lib/usePageThatExists";
import { useUrlFilter } from "@/lib/useUrlFilters";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { BulkArchive } from "./BulkArchive";
import {
  BoardSelectionBar, ClientRow, ClientsEmpty, ClientsError, ClientsTableHead, ColumnsMenu, FilterMenu, SearchBox, SkeletonRows,
  SoonButton, StatusTabs, TableFooter, DownloadIcon,
} from "./ClientsBoard";
import { COLUMNS, DEFAULT_COLUMNS, PAGE_SIZES, type ColumnId } from "./clientsBoardData";
import { ClientEditor } from "./ClientForm";
import { Contacts } from "./Contacts";
import { NoBusinessSource } from "./NoBusinessSource";
import { EligibilityBadge, PinSection } from "./ReleaseLinks";
import { SelectableValue } from "./SelectableValue";
import { ClientStatusBadge, SuspendActions, SuspensionNote } from "./Suspension";
import {
  type ClientSummary,
  useArchiveClientMutation,
  useGetClientQuery,
  useGetClientCountsQuery,
  useGetClientSummaryQuery,
} from "./fleetApi";
import {
  KIND_LABELS,
  POLICY_LABELS,
  STAGE_LABELS,
  labelOf,
} from "./labels";

const FILTERS = [
  "search",
  "stage",
  "status",
  "support_policy",
  "kind",
  "health",
  "updates_blocked",
  "page_size",
] as const;
type Values = Record<(typeof FILTERS)[number], string>;

/** The status tabs, split as the server counts them: UAT and Live are the active clients of that stage. "All" is the server's default list. */
const TABS = [
  { value: "all", label: "All", filter: { stage: "", status: "" } },
  { value: "uat", label: "UAT", filter: { stage: "uat", status: "active" } },
  { value: "live", label: "Live", filter: { stage: "live", status: "active" } },
  { value: "stopped", label: "Stopped", filter: { stage: "", status: "suspended" } },
  { value: "archived", label: "Archived", filter: { stage: "", status: "archived" } },
] as const;

function tabOf({ stage, status }: Values): string {
  return (
    TABS.find(
      (tab) => tab.filter.stage === stage && tab.filter.status === status,
    )?.value ?? ""
  );
}

function Detail({
  label,
  children,
}: {
  label: string;
  children: React.ReactNode;
}) {
  return (
    <div className="grid grid-cols-3 gap-2 py-2">
      <dt className="text-muted-foreground">{label}</dt>
      <dd className="col-span-2 break-words text-foreground">{children}</dd>
    </div>
  );
}

function ClientSheet({
  id,
  canManage,
  close,
  returnFocus,
}: {
  id: string;
  canManage: boolean;
  close: () => void;
  returnFocus: () => void;
}) {
  const { currentData: client, error, refetch } = useGetClientQuery(id);
  const [archive] = useArchiveClientMutation();
  const me = useMe();
  const readsBusiness = hasPermission(me, "clients.business_metrics");
  const readsFinance = clientFinanceReaders.some((key) => hasPermission(me, key)); // the client's finance page (F7a)
  const editsBrand = hasPermission(me, "clients.brand.edit"); // W-2: the client's brand page (the server checks again)
  const canSuspend = hasPermission(me, "clients.suspend"); // PR 3i: suspend and un-suspend (the server checks again)
  const managesPackages = hasPermission(me, "features.manage"); // the Package tab: record only, nothing delivered
  // the Features file tab: signing requests and signed files (features.manage or features.sign; decision 36)
  const readsFeatureFiles = managesPackages || hasPermission(me, "features.sign");
  const readsDeployments = deployReaders.some((key) => hasPermission(me, key)); // the Deployments tab (PR 3g)
  // Every section stays mounted (the inactive ones hidden), so a choice or a form in progress survives a tab switch.
  const [section, setSection] = useState("details");
  return (
    <Sheet
      open
      onOpenChange={(open) => {
        if (!open) close();
      }}
    >
      <SheetContent
        className="w-full sm:max-w-lg overflow-y-auto"
        onCloseAutoFocus={(event) => {
          event.preventDefault();
          returnFocus();
        }}
      >
        <SheetHeader className="border-b pb-4 mb-4">
          <SheetTitle className="break-words pe-8">
            {client?.name ?? "Client details"}
          </SheetTitle>
          <SheetDescription>
            {client
              ? `${labelOf(KIND_LABELS, client.kind)} · ${client.slug}`
              : "Client details"}
          </SheetDescription>
          {client && (
            <div className="mt-3 flex flex-wrap items-center gap-2">
              <Badge variant="silver">
                {labelOf(STAGE_LABELS, client.stage)}
              </Badge>
              <ClientStatusBadge client={client} />
              {readsBusiness && (
                <Link
                  to={businessPath(client.id)}
                  className="text-sm font-medium text-primary-text hover:underline"
                >
                  Business numbers
                </Link>
              )}
              {readsFinance && (
                <Link
                  to={clientContractsPath(client.id)}
                  className="text-sm font-medium text-primary-text hover:underline"
                >
                  Finance
                </Link>
              )}
              {editsBrand && client.kind === "customer" && client.status !== "archived" && (
                <Link
                  to={clientBrandPath(client.id)}
                  className="text-sm font-medium text-primary-text hover:underline"
                >
                  Brand
                </Link>
              )}
              <SalesHistoryLink clientId={client.id} />
              {(canManage || canSuspend) && (
                <div className="ms-auto flex flex-wrap gap-2">
                  {canSuspend && <SuspendActions client={client} />}
                  {canManage && client.status !== "archived" && (
                    <ClientEditor client={client} />
                  )}
                  {!canManage ? null : client.status === "archived" ? (
                    <ConfirmAction
                      trigger="Restore"
                      title={`Restore ${client.name}?`}
                      confirmLabel="Restore client"
                      success="Client restored."
                      description={
                        <p>
                          The client comes back as active, with its servers and
                          contacts as they were.
                        </p>
                      }
                      version={client.version}
                      run={(version) =>
                        archive({ id: client.id, version, restore: true })
                      }
                    />
                  ) : (
                    <ConfirmAction
                      trigger="Archive"
                      danger
                      title={`Archive ${client.name}?`}
                      confirmLabel="Archive client"
                      success="Client archived."
                      description={
                        <>
                          <p>
                            An archived client is kept for history and hidden
                            from the default list. Nothing is deleted, and it
                            can be restored.
                          </p>
                          <p>
                            Its servers stay assigned; no server can be newly
                            assigned to it while it is archived.
                          </p>
                        </>
                      }
                      version={client.version}
                      run={(version) => archive({ id: client.id, version })}
                    />
                  )}
                </div>
              )}
            </div>
          )}
        </SheetHeader>
        <div>
          {error ? (
            <div className="pt-6">
              <QueryError
                title="Could not load this client"
                error={error}
                retry={refetch}
              />
            </div>
          ) : !client ? (
            <div className="pt-6">
              <Spinner />
            </div>
          ) : (
            <>
            {client.business_source_missing && <NoBusinessSource />}
            <Tabs value={section} onValueChange={setSection} className="pt-2">
              {/* wraps rather than widening the sheet when a reader has every tab */}
              <TabsList aria-label="Client sections" className="h-auto flex-wrap justify-start">
                <TabsTrigger value="details">Details</TabsTrigger>
                <TabsTrigger value="contacts">
                  Contacts
                  <span className="ml-1 rounded-full bg-gray-200 px-1.5 text-xs text-gray-700">
                    {client.contacts.length}
                  </span>
                </TabsTrigger>
                <TabsTrigger value="releases">Releases</TabsTrigger>
                {managesPackages && <TabsTrigger value="package">Package</TabsTrigger>}
                {readsFeatureFiles && <TabsTrigger value="features-file" className="whitespace-nowrap">Features file</TabsTrigger>}
                {readsDeployments && <TabsTrigger value="deployments">Deployments</TabsTrigger>}
              </TabsList>
              <TabsContent
                value="details"
                forceMount
                hidden={section !== "details"}
                className="space-y-4"
              >
                <dl className="divide-y divide-border text-sm">
                  <Detail label="Stage">
                    {labelOf(STAGE_LABELS, client.stage)}
                  </Detail>
                  <Detail label="Status">
                    <ClientStatusBadge client={client} />
                  </Detail>
                  <Detail label="Support policy">
                    {labelOf(POLICY_LABELS, client.support_policy)}
                  </Detail>
                  <Detail label="Support until">
                    <Day value={client.support_until} />
                  </Detail>
                  <Detail label="Contract">
                    {client.contract_start || client.contract_end ? (
                      <>
                        <Day value={client.contract_start} /> –{" "}
                        <Day value={client.contract_end} />
                      </>
                    ) : (
                      <>
                        <span>—</span>
                        {readsFinance && (
                          <Link to={clientContractsPath(client.id)} className="ms-3 text-primary-text underline-offset-4 hover:underline">
                            Record the contract
                          </Link>
                        )}
                      </>
                    )}
                  </Detail>
                  <Detail label="Support WhatsApp group link">
                    {client.support_whatsapp_url ? (
                      <SelectableValue value={client.support_whatsapp_url} label="Support WhatsApp group link" />
                    ) : (
                      <span className="text-muted-foreground">Not set</span>
                    )}
                  </Detail>
                  <Detail label="Notes">
                    <span className="whitespace-pre-wrap">
                      {client.notes || "—"}
                    </span>
                  </Detail>
                  <Detail label="Updates">
                    <EligibilityBadge eligibility={client.update_eligibility} />
                  </Detail>
                </dl>
                {client.status !== "archived" && <SuspensionNote clientId={client.id} />}
                {editsBrand && client.kind === "customer" && <BrandEditNote clientId={client.id} />}
                <p className="text-xs text-muted-foreground">
                  Enforced by the deploy engine: a client that may not receive
                  updates gets no deployment.
                </p>
                {client.stage === "live" && client.status === "active" && (
                  <p
                    role="note"
                    className="rounded-md border border-blue-200 bg-blue-50 p-3 text-sm text-foreground"
                  >
                    This client is live: its servers cannot be unassigned,
                    decommissioned or archived until the client is suspended or
                    archived.
                  </p>
                )}
              </TabsContent>
              <TabsContent
                value="contacts"
                forceMount
                hidden={section !== "contacts"}
              >
                <Contacts client={client} canManage={canManage} />
              </TabsContent>
              <TabsContent
                value="releases"
                forceMount
                hidden={section !== "releases"}
              >
                <PinSection client={client} canManage={canManage} />
              </TabsContent>
              {managesPackages && (
                <TabsContent value="package" forceMount hidden={section !== "package"}>
                  <ClientPackageSection clientId={client.id} clientName={client.name} archived={client.status === "archived"} />
                </TabsContent>
              )}
              {readsFeatureFiles && (
                <TabsContent value="features-file" forceMount hidden={section !== "features-file"}>
                  <FeaturesFileSection clientId={client.id} clientName={client.name} archived={client.status === "archived"} />
                </TabsContent>
              )}
              {readsDeployments && (
                <TabsContent value="deployments" forceMount hidden={section !== "deployments"}>
                  <ClientDeployments client={client} />
                </TabsContent>
              )}
            </Tabs>
            </>
          )}
        </div>
      </SheetContent>
    </Sheet>
  );
}

/**
 * Clients (panel v2 board "Clients list"): a 28 px title with the count, the status tabs with the server's counts, the
 * Filter and Columns menus and instant search (filters and search live in the URL), a selection bar, the list, and
 * a side sheet (Quick details) with the client's details, contacts and releases. A name opens the client's own page.
 */
export function ClientsPage() {
  const me = useMe();
  const tx = useBoardText();
  const { language } = useT();
  const canManage = hasPermission(me, "clients.manage");
  const readsLeads = crmReaders.some((key) => hasPermission(me, key));
  const { values, page, apply, setPage } = useFilterSet(FILTERS);
  const [selected, setSelected] = useUrlFilter("client", "");
  const size = PAGE_SIZES.includes(values.page_size) ? Number(values.page_size) : undefined; // none: the server's own
  const readsHealth = serverReaders.some((key) => hasPermission(me, key));
  // a health filter in a shared link is refused without a server reader, so it is not sent for one
  const health = readsHealth ? values.health : "";
  const clients = useGetClientSummaryQuery({ ...values, health, page, page_size: size });
  const { search: sought, kind: ofKind, support_policy: ofPolicy, updates_blocked } = values;
  const counts = useGetClientCountsQuery({ search: sought, kind: ofKind, support_policy: ofPolicy, health, updates_blocked }).currentData;
  const everyone = useGetClientCountsQuery({ search: "", kind: "", support_policy: "", health: "", updates_blocked: "" }).currentData?.all;
  const opener = useRef<HTMLElement | null>(null);
  const heading = useRef<HTMLDivElement>(null);
  const set = (next: Partial<Values>) => apply(next);
  const rows: ClientSummary[] = useMemo(
    () => (Array.isArray(clients.currentData?.results) ? clients.currentData.results : []),
    [clients.currentData],
  );

  // The Columns menu's choices live in this page's memory only (never the browser's storage).
  const [order, setOrder] = useState<ColumnId[]>(COLUMNS.map((column) => column.id));
  const [shown, setShown] = useState<ColumnId[]>(DEFAULT_COLUMNS);
  const [sort, setSort] = useState<"" | "asc" | "desc">("");
  // the server lists by name: turning one page of several around would show the wrong first client
  const sortable = page === 1 && clients.currentData?.count === rows.length;
  const shownRows = useMemo(
    () => (sort && sortable ? [...rows].sort((a, b) => (sort === "asc" ? 1 : -1) * a.name.toLowerCase().localeCompare(b.name.toLowerCase())) : rows),
    [rows, sort, sortable],
  );

  // Selection belongs to the rows on screen: a new page, filter or tab starts with nothing selected.
  const [selection, setSelection] = useState<Record<string, boolean>>({});
  const listKey = JSON.stringify([values, page]);
  useEffect(() => setSelection({}), [listKey]);
  const chosen = rows.filter((client) => selection[client.id]);

  const archivedTab = values.status === "archived";
  const { stage, status, kind, support_policy, search } = values;
  const count = clients.currentData?.count;
  const gone = usePageThatExists(clients.error, page, setPage);
  const failed = clients.isError && !gone;
  const loading = !clients.currentData && !failed;
  const hasFilters = Boolean(search || stage || status || kind || support_policy || health || updates_blocked);
  const pageSize = size ?? 50;
  const selectable = canManage;
  const allChosen = rows.length > 0 && chosen.length === rows.length ? true : chosen.length ? "indeterminate" : false;

  const clearAll = () => apply({ search: "", stage: "", status: "", support_policy: "", kind: "", health: "", updates_blocked: "" });
  const terms = [
    stage && tx(labelOf(STAGE_LABELS, stage)),
    status === "suspended" ? tx("Stopped") : status === "archived" ? tx("Archived") : "",
    kind && tx(labelOf(KIND_LABELS, kind)),
    support_policy && tx(labelOf(POLICY_LABELS, support_policy)),
    ...health.split(",").filter(Boolean).map((key) => tx(({ healthy: "Healthy", warn: "Warning", down: "Down" } as Record<string, string>)[key] ?? key)),
    updates_blocked === "true" && tx("Updates blocked"),
    search && `"${search}"`,
  ].filter(Boolean).join(", ");

  const table = (
    <div className={clients.isFetching && !loading ? "opacity-55 transition-opacity" : undefined}>
      <div className="relative overflow-x-auto"><div role="table" aria-label="Clients" className="min-[640px]:min-w-[660px]">
        <ClientsTableHead order={order} shown={shown} selectable={selectable} all={allChosen} sort={sortable ? sort : ""} sortable={sortable} label={tx("Sort by")}
          onAll={(on) => setSelection(on ? Object.fromEntries(rows.map((client) => [client.id, true])) : {})}
          onSort={() => setSort(sort === "" ? "asc" : sort === "asc" ? "desc" : "")} />
        {loading ? <SkeletonRows order={order} shown={shown} selectable={selectable} /> : (
          <div role="rowgroup" className="flex flex-col gap-0.5 pt-1">
            {shownRows.map((client) => (
              <ClientRow key={client.id} client={client} order={order} shown={shown} selectable={selectable}
                selected={Boolean(selection[client.id])}
                onSelect={(on) => setSelection((current) => ({ ...current, [client.id]: on }))}
                onQuickView={() => { opener.current = null; setSelected(client.id); }} />
            ))}
          </div>
        )}
      </div></div>
      {count !== undefined && (
        <TableFooter page={page} pageSize={pageSize} rows={rows.length} count={count} hasPrevious={Boolean(clients.currentData?.previous)}
          hasNext={Boolean(clients.currentData?.next)} onPage={setPage} onPageSize={(size) => apply({ page_size: size === "50" ? "" : size })} />
      )}
    </div>
  );
  const framed = (inner: React.ReactNode) => <div className="rounded-xl border border-line p-1.5 pb-0">{inner}</div>;

  return (
    <TooltipProvider delayDuration={150}>
      <section className="container flex min-w-0 flex-col gap-6 [line-height:normal]">
        <div ref={heading} tabIndex={-1} className="outline-none">
          <ListHeader
            title={tx("Clients")}
            count={everyone ?? counts?.all}
            actions={(
              <>
                <SoonButton><DownloadIcon />{tx("Export")}</SoonButton>
                {canManage && <ClientEditor newLabel={tx("New client")} />}
              </>
            )}
          />
        </div>
        {loading && (
          <div role="status" className="-mb-3 flex items-center gap-2 text-[12.5px] text-t3">
            <Loader2 aria-hidden="true" className="size-3.5 animate-spin motion-reduce:animate-none" />{tx("Loading clients…")}
          </div>
        )}
        <div className="flex flex-wrap items-center gap-2">
          <div className="max-w-full overflow-x-auto"><StatusTabs label="Client status" value={tabOf(values)} dim={loading}
            tabs={TABS.map((tab) => ({ value: tab.value, name: tx(tab.label), count: counts?.[tab.value] }))}
            onChange={(value) => { const tab = TABS.find((candidate) => candidate.value === value); if (tab) set(tab.filter); }} /></div>
          <FilterMenu values={{ stage, status, support_policy, kind, health, updates_blocked }} search={search} readsHealth={readsHealth}
            onApply={(next) => set(next)} />
          <ColumnsMenu order={order} shown={shown} onOrder={setOrder} onShown={setShown} />
          <SearchBox className="ms-auto max-sm:w-full" label="Search clients" placeholder={tx("Search by name or slug")} value={search} onSearch={(next) => set({ search: next })} />
        </div>
        <BoardSelectionBar count={chosen.length} onClear={() => setSelection({})}>
          <BulkArchive label={tx(archivedTab ? "Restore" : "Archive")} restore={archivedTab} onDone={() => setSelection({})}
            clients={chosen.filter((client) => (client.status === "archived") === archivedTab)} />
        </BoardSelectionBar>

        {failed && (
          <ClientsError detail={language === "ar" ? "" : describeApiError(clients.error)} retry={() => void clients.refetch()} />
        )}
        {failed && !clients.data ? null
          : clients.currentData && count === 0 ? (
            hasFilters ? (
              <ClientsEmpty icon="search" title={tx("No client matches")}
                text={`${tx("Nothing matches · rule")} ${terms}. ${tx("Clear the filters to see all · rule")} ${everyone ?? ""} ${tx("clients · rule")}.`}
                actions={<Button type="button" variant="secondary" onClick={clearAll}>{tx("Clear filters")}</Button>} />
            ) : (
              <ClientsEmpty icon="users" title={tx("No clients yet")}
                text={tx("A client is a company that runs its own platform. Start with the first one and the panel sets up the rest.")}
                actions={(
                  <>
                    {canManage && <ClientEditor newLabel={tx("New client")} />}
                    {readsLeads && <Button asChild variant="secondary"><Link to="/crm/leads">{tx("Open leads")}</Link></Button>}
                  </>
                )} />
            )
          ) : framed(failed ? <div className="opacity-55">{table}</div> : table)}

        {selected && (
          <ClientSheet
            key={selected}
            id={selected}
            canManage={canManage}
            close={() => setSelected("")}
            returnFocus={() => (opener.current?.isConnected ? opener.current : heading.current)?.focus()}
          />
        )}
      </section>
    </TooltipProvider>
  );
}
