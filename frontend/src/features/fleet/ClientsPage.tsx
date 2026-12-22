import { Button } from "@/components/ui/button";
import type { RowSelectionState } from "@tanstack/react-table";
import { CrmDataTable, type ColumnDef } from "@/components/crm/CrmDataTable";
import { FilterDrawer, type FilterGroup } from "@/components/crm/FilterDrawer";
import { ListToolbar } from "@/components/crm/ListToolbar";
import { PageHeader } from "@/components/crm/PageHeader";
import { SelectionBar } from "@/components/crm/SelectionBar";
import { StatusPills } from "@/components/crm/StatusPills";
import { ViewButton } from "@/components/crm/ViewButton";
import { useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router";

import { Badge } from "@/components/ui/badge";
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
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { businessPath } from "@/features/business/businessApi";
import { ClientDeployments } from "@/features/deployments/ClientDeployments";
import { clientFinanceReaders, deployReaders } from "@/components/layout/navigation";
import { SalesHistoryLink } from "@/features/crm/SalesHistoryLink";
import { clientContractsPath } from "@/features/finance/financeApi";
import { BrandEditNote } from "@/features/onboarding/BrandEditPage";
import { clientBrandPath } from "@/features/onboarding/brandEditApi";
import { ClientPackageSection } from "@/features/packages/ClientPackage";
import { FeaturesFileSection } from "@/features/packages/FeaturesFile";
import { useFilterSet } from "@/lib/useFilterSet";
import { useUrlFilter } from "@/lib/useUrlFilters";

import { BulkArchive } from "./BulkArchive";
import { ClientEditor } from "./ClientForm";
import { Contacts } from "./Contacts";
import { NoBusinessSource } from "./NoBusinessSource";
import { EligibilityBadge, PinSection } from "./ReleaseLinks";
import { SelectableValue } from "./SelectableValue";
import { ClientStatusBadge, SuspendActions, SuspensionNote } from "./Suspension";
import {
  type Client,
  type ClientFilters,
  useArchiveClientMutation,
  useGetClientQuery,
  useGetClientsQuery,
} from "./fleetApi";
import {
  CLIENT_STATUS_LABELS,
  ELIGIBILITY_TEXT,
  KIND_LABELS,
  POLICY_LABELS,
  STAGE_LABELS,
  labelOf,
  options,
} from "./labels";

const FILTERS = [
  "search",
  "stage",
  "status",
  "support_policy",
  "kind",
] as const;
type Values = Record<(typeof FILTERS)[number], string>;

type DrawerField = Exclude<keyof Values, "search">;
const filterGroups: FilterGroup<DrawerField>[] = [
  {
    title: "Status & stage",
    fields: [
      {
        name: "stage",
        label: "Stage",
        placeholder: "Any stage",
        options: options(STAGE_LABELS),
      },
      {
        name: "status",
        label: "Status",
        placeholder: "Any status",
        options: [
          ["all", "All, archived included"],
          ...options(CLIENT_STATUS_LABELS),
        ],
      },
    ],
  },
  {
    title: "Kind",
    fields: [
      {
        name: "kind",
        label: "Kind",
        placeholder: "Any kind",
        options: options(KIND_LABELS),
      },
    ],
  },
  {
    title: "Support",
    fields: [
      {
        name: "support_policy",
        label: "Support policy",
        placeholder: "Any policy",
        options: options(POLICY_LABELS),
      },
    ],
  },
];

/** The status tabs: each one is a stage or a status, as the API filters them. "All" is the server's default list. */
const TABS = [
  { value: "all", label: "All", filter: { stage: "", status: "" } },
  { value: "uat", label: "UAT", filter: { stage: "uat", status: "" } },
  { value: "live", label: "Live", filter: { stage: "live", status: "" } },
  {
    value: "suspended",
    label: "Suspended",
    filter: { stage: "", status: "suspended" },
  },
  {
    value: "archived",
    label: "Archived",
    filter: { stage: "", status: "archived" },
  },
] as const;

function tabOf({ stage, status }: Values): string {
  return (
    TABS.find(
      (tab) => tab.filter.stage === stage && tab.filter.status === status,
    )?.value ?? ""
  );
}

/** One tab's count: the same search and filters, one row (the server's `count`). */
function useTabCount(
  values: Values,
  filter: { stage: string; status: string },
) {
  const args: ClientFilters = { ...values, ...filter, page: 1, page_size: 1 };
  return useGetClientsQuery(args).currentData?.count;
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
 * Clients (decision 17): status tabs with the server's counts, instant search and a Filter drawer (all in the URL),
 * a sortable table with column choice and row selection, and a side sheet with details, contacts and releases.
 */
export function ClientsPage() {
  const me = useMe();
  const canManage = hasPermission(me, "clients.manage");
  const { values, page, apply, setPage } = useFilterSet(FILTERS);
  const [selected, setSelected] = useUrlFilter("client", "");
  const clients = useGetClientsQuery({ ...values, page });
  const opener = useRef<HTMLButtonElement>(null);
  const heading = useRef<HTMLDivElement>(null);
  const openClient = useRef(setSelected); // the columns are made once; they call the latest setter
  openClient.current = setSelected;
  const rows: Client[] = useMemo(
    () =>
      Array.isArray(clients.currentData?.results)
        ? clients.currentData.results
        : [],
    [clients.currentData],
  );
  const set = (next: Partial<Values>) => apply(next);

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

  const columns = useMemo<ColumnDef<Client, unknown>[]>(
    () => [
      {
        id: "name",
        accessorFn: (client) => client.name.toLowerCase(),
        meta: { label: "Name" },
        header: "Name",
        cell: ({ row: { original: client } }) => (
          <div className="text-left w-36 font-medium flex flex-col">
            <Button
              type="button"
              variant="link"
              className="h-auto p-0 justify-start text-start font-medium whitespace-normal"
              onClick={(event) => {
                opener.current = event.currentTarget;
                openClient.current(client.id);
              }}
            >
              {client.name}
            </Button>
            <p className="text-sm text-gray-500">{client.slug}</p>
          </div>
        ),
      },
      {
        id: "kind",
        accessorFn: (client) => labelOf(KIND_LABELS, client.kind),
        meta: { label: "Kind", hideable: true },
        header: "Kind",
      },
      {
        id: "stage",
        accessorFn: (client) => labelOf(STAGE_LABELS, client.stage),
        meta: { label: "Stage", hideable: true },
        header: "Stage",
      },
      {
        id: "status",
        accessorFn: (client) => client.status,
        meta: { label: "Status", hideable: true },
        header: "Status",
        // the same truth as the sheet (Supervisor 22:35): "Suspension pending" until the file is installed everywhere
        cell: ({ row: { original: client } }) => <ClientStatusBadge client={client} />,
      },
      {
        id: "policy",
        accessorFn: (client) => labelOf(POLICY_LABELS, client.support_policy),
        meta: { label: "Support policy", hideable: true },
        header: "Support policy",
      },
      {
        id: "updates",
        accessorFn: (client) => (client.update_eligibility?.allowed ? 1 : 0),
        meta: { label: "Updates", hideable: true },
        header: "Updates",
        cell: ({ row: { original: client } }) => (
          <>
            <Badge
              variant={
                client.update_eligibility?.allowed ? "success" : "orange"
              }
            >
              {client.update_eligibility?.allowed ? "Allowed" : "No updates"}
            </Badge>
            <span className="sr-only">
              {ELIGIBILITY_TEXT[client.update_eligibility?.reason] ?? ""}
            </span>
          </>
        ),
      },
      {
        id: "contract_end",
        accessorFn: (client) => client.contract_end ?? "",
        meta: { label: "Contract end", hideable: true },
        header: "Contract end",
        cell: ({ row: { original: client } }) => (
          <Day value={client.contract_end} />
        ),
      },
      {
        id: "actions",
        header: "Actions",
        enableSorting: false,
        cell: ({ row }) => (
          <ViewButton
            onClick={(event) => {
              opener.current = event.currentTarget;
              openClient.current(row.original.id);
            }}
          />
        ),
      },
    ],
    [],
  );

  const archivedTab = values.status === "archived";
  const { stage, status, kind, support_policy } = values;

  return (
    <section className="container min-w-0">
      <div ref={heading} tabIndex={-1}>
        <PageHeader title="Clients" />
      </div>
      <div className="mt-4">
        <StatusPills
          aria-label="Client status"
          selectedStage={tabOf(values)}
          onStageChange={(value) => {
            const tab = TABS.find((candidate) => candidate.value === value);
            if (tab) set(tab.filter);
          }}
          stages={TABS.map((tab) => ({
            value: tab.value,
            name: tab.label,
            count: counts[tab.value],
          }))}
        />
      </div>

      <div className="flex flex-col h-full">
        <ListToolbar
          aria-label="Search clients"
          placeholder="Client name or slug"
          value={values.search}
          onSearch={(search) => set({ search })}
          actions={canManage && <ClientEditor />}
          filter={
            <FilterDrawer
              groups={filterGroups}
              values={{ stage, status, kind, support_policy }}
              onApply={set}
              count={clients.currentData?.count}
            />
          }
        />
        <CrmDataTable
          label="Clients"
          noun="clients"
          data={rows}
          columns={columns}
          getRowId={(client) => client.id}
          selectable={canManage}
          rowLabel={(client) => client.name}
          selection={selection}
          onSelectionChange={setSelection}
          loading={!clients.currentData && !clients.isError}
          fetching={clients.isFetching}
          error={
            clients.isError && (
              <QueryError
                title="Could not load clients"
                error={clients.error}
                retry={clients.refetch}
              />
            )
          }
          count={clients.currentData?.count}
          page={page}
          onPage={setPage}
          hasPrevious={Boolean(clients.currentData?.previous)}
          hasNext={Boolean(clients.currentData?.next)}
        />
      </div>

      {canManage && (
        <SelectionBar
          count={chosen.length}
          noun={["client", "clients"]}
          onClear={() => setSelection({})}
        >
          <BulkArchive
            clients={chosen.filter(
              (client) => (client.status === "archived") === archivedTab,
            )}
            restore={archivedTab}
            onDone={() => setSelection({})}
          />
        </SelectionBar>
      )}

      {selected && (
        <ClientSheet
          key={selected}
          id={selected}
          canManage={canManage}
          close={() => setSelected("")}
          returnFocus={() =>
            (opener.current?.isConnected
              ? opener.current
              : heading.current
            )?.focus()
          }
        />
      )}
    </section>
  );
}
