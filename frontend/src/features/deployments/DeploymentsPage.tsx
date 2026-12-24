import { useMemo, useState } from "react";
import { Link } from "react-router";

import { CrmDataTable, type ColumnDef } from "@/components/crm/CrmDataTable";
import { PageHeader } from "@/components/crm/PageHeader";
import { QueryError } from "@/components/ui/query-error";
import { RelativeTime } from "@/components/ui/when";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { type Deployment, useGetDeploymentsQuery } from "./deploymentsApi";
import { DeploymentStateBadge } from "./parts";

const PAGE_SIZE = 50; // CrmDataTable's page

const deploymentPath = (row: Deployment) => `/deployments/${encodeURIComponent(row.id)}`;

/** An email that may break after its "@" in a narrow cell, never inside a word. */
function Email({ value }: { value: string }) {
  const at = value.indexOf("@");
  if (at < 0) return <>{value}</>;
  return <>{value.slice(0, at + 1)}<wbr />{value.slice(at + 1)}</>;
}

/**
 * The deployments table: one row per server's deployment. `compact` is the client sheet's narrower set (the client is
 * known there). No export of any kind (decision 22).
 */
export function DeploymentsTable({ rows, loading, fetching, error, compact = false }: {
  rows: Deployment[];
  loading: boolean;
  fetching: boolean;
  error?: React.ReactNode;
  compact?: boolean;
}) {
  const tx = useBoardText();
  const [page, setPage] = useState(1); // the server sends its latest 100: paged here, 50 to a page like every list
  const pages = Math.max(1, Math.ceil(rows.length / PAGE_SIZE));
  const current = Math.min(page, pages);
  // Cells stack two facts each (as the CRM's lead name over its company), so every column shows at 1440 and 1600
  // without sideways scrolling, and the client sheet's narrower table fits the sheet.
  const columns = useMemo<ColumnDef<Deployment, unknown>[]>(() => {
    const all: (ColumnDef<Deployment, unknown> | false)[] = [
      !compact && {
        id: "client",
        accessorFn: (row) => row.client_name.toLowerCase(),
        meta: { label: "Client" },
        header: tx("Client"),
        cell: ({ row: { original: row } }) => (
          <div className="flex w-36 flex-col">
            <Link to={deploymentPath(row)} className="font-medium text-primary-text hover:underline">{row.client_name}</Link>
            <span className="text-sm text-gray-500">{row.client_slug}</span>
          </div>
        ),
      },
      {
        id: "release",
        accessorFn: (row) => row.tag,
        meta: { label: compact ? "Release and server" : "Release and servers" },
        header: tx(compact ? "Release" : "Release and server"),
        cell: ({ row: { original: row } }) => (
          <div className="flex max-w-[12rem] flex-col">
            <Link to={deploymentPath(row)} className="whitespace-nowrap font-medium text-primary-text hover:underline">{row.tag}</Link>
            <span className="break-words text-sm text-gray-600">{tx("to")} {row.server_label}</span>
            {compact && <span className="break-words text-xs text-gray-500">{tx("by")} <Email value={row.requested_by} /></span>}
          </div>
        ),
      },
      {
        id: "state",
        accessorFn: (row) => row.state,
        meta: { label: "State" },
        header: tx("State"),
        cell: ({ row: { original: row } }) => (
          compact ? (
            <div className="flex flex-col items-start gap-1">
              <DeploymentStateBadge state={row.state} />
              <span className="text-xs text-gray-500">{tx("requested")} <RelativeTime value={row.created_at} now={new Date()} /></span>
            </div>
          ) : <DeploymentStateBadge state={row.state} />
        ),
      },
      !compact && {
        id: "requested_by",
        accessorFn: (row) => row.requested_by,
        meta: { label: "Requested by", hideable: true },
        header: tx("Requested by"),
        cell: ({ row: { original: row } }) => <span className="text-sm"><Email value={row.requested_by} /></span>,
      },
      !compact && {
        id: "created",
        accessorFn: (row) => row.created_at,
        meta: { label: "Created and finished", hideable: true },
        header: tx("Created"),
        cell: ({ row: { original: row } }) => (
          <div className="flex flex-col whitespace-nowrap">
            <RelativeTime value={row.created_at} now={new Date()} />
            <span className="text-sm text-gray-500">
              finished <RelativeTime value={row.finished_at ?? row.settled_at} now={new Date()} empty="not yet" />
            </span>
          </div>
        ),
      },
    ];
    return all.filter((column): column is ColumnDef<Deployment, unknown> => Boolean(column));
  }, [compact, tx]);

  return (
    <CrmDataTable
      label={tx("Deployments")}
      noun="deployments"
      data={rows.slice((current - 1) * PAGE_SIZE, current * PAGE_SIZE)}
      columns={columns}
      getRowId={(row) => row.id}
      loading={loading}
      fetching={fetching}
      error={error}
      count={loading ? undefined : rows.length}
      page={current}
      onPage={setPage}
      hasPrevious={current > 1}
      hasNext={current < pages}
    />
  );
}

/** Every deployment the reader may see, newest first (the server's latest 100). Opens each one's page. */
export function DeploymentsPage() {
  const list = useGetDeploymentsQuery();
  const rows = list.currentData?.results ?? [];
  return (
    <section className="container min-w-0">
      <PageHeader title="Deployments" />
      <p className="mt-4 text-sm text-gray-600">
        Each row is one server&apos;s deployment of a release. To deploy, open a client and use Deploy on its Deployments tab.
      </p>
      <div className="mt-4 flex h-full flex-col">
        <DeploymentsTable
          rows={rows}
          loading={!list.currentData && !list.isError}
          fetching={list.isFetching}
          error={list.isError && <QueryError title="Could not load deployments" error={list.error} retry={list.refetch} />}
        />
      </div>
    </section>
  );
}
