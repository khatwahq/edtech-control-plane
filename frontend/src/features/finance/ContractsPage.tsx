import { useMemo, useRef } from "react";
import { FinanceTabs } from "./expenses/bits";
import { Link, useNavigate } from "react-router";

import { CrmDataTable, type ColumnDef } from "@/components/crm/CrmDataTable";
import { FilterDrawer, type FilterGroup } from "@/components/crm/FilterDrawer";
import { ListToolbar } from "@/components/crm/ListToolbar";
import { PageHeader } from "@/components/crm/PageHeader";
import { StatusPills } from "@/components/crm/StatusPills";
import { ViewButton } from "@/components/crm/ViewButton";
import { clientReaders } from "@/components/layout/navigation";
import { Badge } from "@/components/ui/badge";
import { Day } from "@/components/ui/day";
import { QueryError } from "@/components/ui/query-error";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { cairoToday } from "@/lib/datetime";
import { useFilterSet } from "@/lib/useFilterSet";

import { NewContractDialog } from "./ContractDialogs";
import { type ContractState, STATE_TEXT, byClient, contractState, firstStart, versionOn } from "./contracts";
import { type Contract, clientContractsPath, useGetContractsQuery } from "./financeApi";
import { MODEL_TEXT, formatMinor } from "./format";

const FILTERS = ["search", "state", "model"] as const;
type Values = Record<(typeof FILTERS)[number], string>;

const filterGroups: FilterGroup<"model">[] = [
  {
    title: "Commission",
    fields: [{
      name: "model", label: "Commission model", placeholder: "Any model",
      options: [...Object.entries(MODEL_TEXT), ["none", "No commission terms"]],
    }],
  },
];

const TABS: { value: "" | ContractState; label: string }[] = [
  { value: "", label: "All" },
  { value: "in_force", label: STATE_TEXT.in_force },
  { value: "upcoming", label: STATE_TEXT.upcoming },
  { value: "ended", label: STATE_TEXT.ended },
];

const STATE_BADGE: Record<ContractState, "success" | "secondary" | "orange"> = { in_force: "success", upcoming: "orange", ended: "secondary" };

interface Row {
  contract: Contract;
  count: number;
  state: ContractState;
  model: string;
}

function matches(row: Row, { search, model }: Values): boolean {
  const text = search.trim().toLowerCase();
  const found = !text || [row.contract.client.name, row.contract.client.slug, row.contract.number].some((value) => value.toLowerCase().includes(text));
  return found && (!model || row.model === model);
}

/**
 * Finance > Contracts (design/finance.md §1.1), in the look of the CRM's leads list: the hero, pill tabs with counts,
 * the toolbar with its search and Filter drawer, and the table. One row per client with its current contract (a
 * client's contracts never overlap); its page lists every contract and version. Read with finance.view or
 * finance.manage. A contract's own terms are not the client's sales, so they need nothing more (§7.1); nothing here
 * downloads, copies or exports (decision 22). Every filter is applied on the rows the API sent (at most 200).
 */
export function ContractsPage() {
  const me = useMe();
  // choosing the client needs the client list, which is the client readers' (fleet CLIENT_READERS)
  const canCreate = hasPermission(me, "finance.manage") && clientReaders.some((key) => hasPermission(me, key));
  const { values, apply } = useFilterSet(FILTERS);
  const contracts = useGetContractsQuery({});
  const navigate = useNavigate();
  const openClient = useRef(navigate);
  openClient.current = navigate;
  const today = cairoToday();

  const all: Row[] = useMemo(() => byClient(contracts.currentData?.results ?? []).map(({ contract, count }) => ({
    contract,
    count,
    state: contractState(contract, today),
    model: versionOn(contract, today)?.commission_terms?.model ?? "none",
  })), [contracts.currentData, today]);
  const searched = all.filter((row) => matches(row, values));
  const rows = searched.filter((row) => !values.state || row.state === values.state);
  const counts = Object.fromEntries(TABS.map((tab) => [tab.value, contracts.currentData ? searched.filter((row) => !tab.value || row.state === tab.value).length : undefined]));

  const columns = useMemo<ColumnDef<Row, unknown>[]>(() => [
    {
      id: "client",
      accessorFn: (row) => row.contract.client.name.toLowerCase(),
      meta: { label: "Client" },
      header: "Client",
      cell: ({ row: { original } }) => (
        <div className="flex w-40 flex-col text-left font-medium">
          <Link className="text-primary-text hover:underline" to={clientContractsPath(original.contract.client.id)}>{original.contract.client.name}</Link>
          <p className="text-sm text-gray-500">{original.contract.client.slug}</p>
        </div>
      ),
    },
    {
      id: "number",
      accessorFn: (row) => row.contract.number,
      meta: { label: "Contract" },
      header: "Contract",
      cell: ({ row: { original } }) => (
        <div className="flex flex-col">
          <span>{original.contract.number}</span>
          {original.count > 1 && <span className="text-xs text-gray-500">{`${original.count} contracts`}</span>}
        </div>
      ),
    },
    {
      id: "state",
      accessorFn: (row) => row.state,
      meta: { label: "State", hideable: true },
      header: "State",
      cell: ({ row: { original } }) => <Badge variant={STATE_BADGE[original.state]}>{STATE_TEXT[original.state]}</Badge>,
    },
    {
      id: "plan",
      accessorFn: (row) => versionOn(row.contract, today)?.plan ?? "",
      meta: { label: "Plan", hideable: true },
      header: "Plan",
    },
    {
      id: "fee",
      accessorFn: (row) => versionOn(row.contract, today)?.base_fee_minor ?? -1,
      meta: { label: "Base fee", hideable: true },
      header: "Base fee",
      cell: ({ row: { original } }) => {
        const version = versionOn(original.contract, today);
        return <span className="tabular-nums">{version?.base_fee_minor === null ? "None" : formatMinor(version?.base_fee_minor, version?.currency)}</span>;
      },
    },
    {
      id: "commission",
      accessorFn: (row) => MODEL_TEXT[row.model] ?? "None",
      meta: { label: "Commission", hideable: true },
      header: "Commission",
    },
    {
      id: "starts",
      accessorFn: (row) => firstStart(row.contract) ?? "",
      meta: { label: "Since", hideable: true },
      header: "Since",
      cell: ({ row: { original } }) => <Day value={firstStart(original.contract)} />,
    },
    {
      id: "ends",
      accessorFn: (row) => row.contract.ends_on ?? "9999",
      meta: { label: "Until", hideable: true },
      header: "Until",
      cell: ({ row: { original } }) => original.contract.ends_on ? <Day value={original.contract.ends_on} /> : <span className="text-gray-500">Open-ended</span>,
    },
    {
      id: "actions",
      header: "Actions",
      enableSorting: false,
      cell: ({ row }) => <ViewButton onClick={() => openClient.current(clientContractsPath(row.original.contract.client.id))} />,
    },
  ], [today]);

  return (
    <section className="container min-w-0">
      <PageHeader title="Contracts" />
      <div className="mt-4"><FinanceTabs current="contracts" /></div>
      <div className="mt-4">
        <StatusPills
          aria-label="Contract state"
          selectedStage={values.state}
          onStageChange={(state) => apply({ state })}
          stages={TABS.map((tab) => ({ value: tab.value, name: tab.label, count: counts[tab.value] }))}
        />
      </div>
      <div className="flex flex-col h-full">
        <ListToolbar
          aria-label="Search contracts"
          placeholder="Client name, slug or contract number"
          value={values.search}
          onSearch={(search) => apply({ search })}
          actions={canCreate && <NewContractDialog />}
          filter={<FilterDrawer groups={filterGroups} values={{ model: values.model }} onApply={(next) => apply(next)} count={rows.length} />}
        />
        <CrmDataTable
          label="Contracts"
          noun="clients"
          data={rows}
          columns={columns}
          getRowId={(row) => row.contract.client.id}
          loading={!contracts.currentData && !contracts.isError}
          fetching={contracts.isFetching}
          error={contracts.isError && <QueryError title="Could not load contracts" error={contracts.error} retry={contracts.refetch} />}
          count={contracts.currentData ? rows.length : undefined}
          page={1}
          onPage={() => undefined}
          hasPrevious={false}
          hasNext={false}
        />
      </div>
    </section>
  );
}
