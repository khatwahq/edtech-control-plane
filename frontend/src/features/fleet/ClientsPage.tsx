import { Loader2 } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link, Navigate, useSearchParams } from "react-router";

import { countedAr } from "@/components/crm/countedNoun";
import { ListHeader } from "@/components/layout/PageHeader";
import { Button } from "@/components/ui/button";
import { TooltipProvider } from "@/components/ui/tooltip";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { crmReaders, serverReaders } from "@/components/layout/navigation";
import { useT } from "@/i18n";
import { describeApiError } from "@/lib/api/errorMessages";
import { useFilterSet } from "@/lib/useFilterSet";
import { usePageThatExists } from "@/lib/usePageThatExists";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { BulkArchive } from "./BulkArchive";
import {
  BoardSelectionBar, ClientRow, ClientsEmpty, ClientsError, ClientsTableHead, ColumnsMenu, FilterMenu, SearchBox, SkeletonRows,
  SoonButton, StatusTabs, TableFooter, DownloadIcon,
} from "./ClientsBoard";
import { COLUMNS, DEFAULT_COLUMNS, PAGE_SIZES, type ColumnId } from "./clientsBoardData";
import { ClientEditor } from "./ClientForm";
import { clientPagePath } from "./clientPath";
import {
  type ClientSummary,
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

/** The sheet's tabs that the client's page names differently; it reads "releases" and "deployments" itself. */
const OLD_TABS: Record<string, string> = { package: "features", "features-file": "features", contacts: "people" };

/**
 * Clients (panel v2 board "Clients list"): a 28 px title with the count, the status tabs with the server's counts, the
 * Filter and Columns menus and instant search (filters and search live in the URL), a selection bar and the list. A row
 * opens the client's own page, the hub.
 */
export function ClientsPage() {
  const [params] = useSearchParams();
  const client = params.get("client");
  if (!client) return <ClientsList />;
  // an old link to the sheet that stood here: the client's own page, on the tab that holds what the link named
  const named = params.get("tab");
  const tab = named && (OLD_TABS[named] ?? named);
  return <Navigate replace to={`${clientPagePath(client)}${tab ? `?tab=${encodeURIComponent(tab)}` : ""}`} />;
}

function ClientsList() {
  const me = useMe();
  const tx = useBoardText();
  const { language } = useT();
  const canManage = hasPermission(me, "clients.manage");
  const readsLeads = crmReaders.some((key) => hasPermission(me, key));
  const { values, page, apply, setPage } = useFilterSet(FILTERS);
  const size = PAGE_SIZES.includes(values.page_size) ? Number(values.page_size) : undefined; // none: the server's own
  const readsHealth = serverReaders.some((key) => hasPermission(me, key));
  // a health filter in a shared link is refused without a server reader, so it is not sent for one
  const health = readsHealth ? values.health : "";
  const clients = useGetClientSummaryQuery({ ...values, health, page, page_size: size });
  const { search: sought, kind: ofKind, support_policy: ofPolicy, updates_blocked } = values;
  const counts = useGetClientCountsQuery({ search: sought, kind: ofKind, support_policy: ofPolicy, health, updates_blocked }).currentData;
  const everyone = useGetClientCountsQuery({ search: "", kind: "", support_policy: "", health: "", updates_blocked: "" }).currentData?.all;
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
                onSelect={(on) => setSelection((current) => ({ ...current, [client.id]: on }))} />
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
                text={`${tx("Nothing matches · rule")} ${terms}. ${everyone && everyone > 2
                  ? `${tx("Clear the filters to see all · rule")} ${(language === "ar" && countedAr("clients", everyone)) || `${everyone} ${tx("clients · rule")}`}`
                  : tx("Clear the filters to see every client · rule")}.`}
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
      </section>
    </TooltipProvider>
  );
}
