import { useMemo, useState } from "react";
import { Link } from "react-router";

import { CrmDataTable, type ColumnDef } from "@/components/crm/CrmDataTable";
import { RelativeTime } from "@/components/ui/when";
import { useBoardText } from "@/pages/designV2/useBoardText";

import type { Deployment } from "./deploymentsApi";
import { DeploymentStateBadge } from "./parts";

const PAGE_SIZE = 50; // CrmDataTable's page

const deploymentPath = (row: Deployment) => `/deployments/${encodeURIComponent(row.id)}`;

/** An email that may break after its "@" in a narrow cell, never inside a word. */
function Email({ value }: { value: string }) {
  const at = value.indexOf("@");
  if (at < 0) return <>{value}</>;
  return <>{value.slice(0, at + 1)}<wbr />{value.slice(at + 1)}</>;
}

/** One client's deployments, on its sheet and its finance page: one row per server's deployment. No export of any kind (decision 22). */
export function DeploymentsTable({ rows, loading, fetching, error }: {
  rows: Deployment[];
  loading: boolean;
  fetching: boolean;
  error?: React.ReactNode;
}) {
  const tx = useBoardText();
  const [page, setPage] = useState(1); // the server sends its latest 100: paged here, 50 to a page like every list
  const pages = Math.max(1, Math.ceil(rows.length / PAGE_SIZE));
  const current = Math.min(page, pages);
  // Cells stack two or three facts each, so the table fits the sheet.
  const columns = useMemo<ColumnDef<Deployment, unknown>[]>(() => [
      {
        id: "release",
        accessorFn: (row) => row.tag,
        meta: { label: "Release and server" },
        header: tx("Release"),
        cell: ({ row: { original: row } }) => (
          <div className="flex max-w-[12rem] flex-col">
            <Link to={deploymentPath(row)} className="whitespace-nowrap font-medium text-primary-text hover:underline">{row.tag}</Link>
            <span className="break-words text-sm text-t2">{tx("to")} {row.server_label}</span>
            <span className="break-words text-xs text-t3">{tx("by")} <Email value={row.requested_by} /></span>
          </div>
        ),
      },
      {
        id: "state",
        accessorFn: (row) => row.state,
        meta: { label: "State" },
        header: tx("State"),
        cell: ({ row: { original: row } }) => (
          <div className="flex flex-col items-start gap-1">
            <DeploymentStateBadge state={row.state} />
            <span className="text-xs text-t3">{tx("requested")} <RelativeTime value={row.created_at} now={new Date()} /></span>
          </div>
        ),
      },
  ], [tx]);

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
