import { Building2 } from "lucide-react";
import { useRef } from "react";

import { Badge, Day } from "@/components/ui/badge";
import { ConfirmAction } from "@/components/ui/confirm-action";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { EmptyState } from "@/components/ui/empty-state";
import { FilterForm, type FilterField } from "@/components/ui/filter-form";
import { Pager } from "@/components/ui/pager";
import { QueryError } from "@/components/ui/query-error";
import { TableSkeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { useFilterSet } from "@/lib/useFilterSet";
import { useUrlFilter } from "@/lib/useUrlFilters";

import { ClientEditor } from "./ClientForm";
import { Contacts } from "./Contacts";
import { EligibilityBadge, PinSection } from "./ReleaseLinks";
import { type Client, useArchiveClientMutation, useGetClientQuery, useGetClientsQuery } from "./fleetApi";
import { CLIENT_STATUS_LABELS, KIND_LABELS, POLICY_LABELS, STAGE_LABELS, labelOf, options } from "./labels";

const FILTERS = ["search", "stage", "status", "support_policy", "kind"] as const;
const FIELDS: FilterField<(typeof FILTERS)[number]>[] = [
  { name: "search", label: "Search", kind: "search", placeholder: "Client name or slug" },
  { name: "stage", label: "Stage", kind: "select", options: [["", "Any stage"], ...options(STAGE_LABELS)] },
  { name: "status", label: "Status", kind: "select", options: [["", "Active and suspended"], ...options(CLIENT_STATUS_LABELS), ["all", "All, archived included"]] },
  { name: "support_policy", label: "Support policy", kind: "select", options: [["", "Any policy"], ...options(POLICY_LABELS)] },
  { name: "kind", label: "Kind", kind: "select", options: [["", "Any kind"], ...options(KIND_LABELS)] },
];

function statusTone(status: string) {
  return status === "active" ? "success" : status === "suspended" ? "warning" : "muted";
}

function Detail({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="grid grid-cols-3 gap-2 py-1.5">
      <dt className="text-ink-muted">{label}</dt>
      <dd className="col-span-2 break-words text-ink">{children}</dd>
    </div>
  );
}

function ClientSheet({ id, canManage, close, returnFocus }: { id: string; canManage: boolean; close: () => void; returnFocus: () => void }) {
  const { currentData: client, error, refetch } = useGetClientQuery(id);
  const [archive] = useArchiveClientMutation();
  return (
    <Dialog open onOpenChange={(open) => { if (!open) close(); }}>
      <DialogContent variant="sheet" onCloseAutoFocus={(event) => { event.preventDefault(); returnFocus(); }}>
        <DialogTitle className="break-words pe-8">{client?.name ?? "Client details"}</DialogTitle>
        <DialogDescription>{client ? `${labelOf(KIND_LABELS, client.kind)} · ${client.slug}` : "Client details"}</DialogDescription>
        {error ? <QueryError title="Could not load this client" error={error} retry={refetch} /> : !client ? <Spinner /> : (
          <div className="mt-4 space-y-4">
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
            {canManage && (
              <div className="flex flex-wrap gap-2">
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
            <PinSection client={client} canManage={canManage} />
            <Contacts client={client} canManage={canManage} />
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}

/** Clients (decision 17): filters in the URL, page-numbered, a side panel with details and contacts. */
export function ClientsPage() {
  const me = useMe();
  const canManage = hasPermission(me, "clients.manage");
  const { values, page, apply, setPage } = useFilterSet(FILTERS);
  const [selected, setSelected] = useUrlFilter("client", "");
  const clients = useGetClientsQuery({ ...values, page });
  const opener = useRef<HTMLButtonElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const rows: Client[] = Array.isArray(clients.currentData?.results) ? clients.currentData.results : [];
  const filtered = FILTERS.some((name) => values[name]);

  return (
    <section className="space-y-5">
      <header className="flex items-center justify-between gap-3">
        <h1 ref={heading} tabIndex={-1} className="text-h3 font-semibold text-ink">Clients</h1>
        {canManage && <ClientEditor />}
      </header>
      <FilterForm key={JSON.stringify(values)} label="Filter clients" fields={FIELDS} values={values} apply={apply} />
      {clients.isError ? <QueryError title="Could not load clients" error={clients.error} retry={clients.refetch} />
        : !clients.currentData ? <TableSkeleton label="Loading clients" />
        : !rows.length ? <EmptyState icon={Building2} title={filtered ? "No matching clients" : "No clients yet"} />
        : (
          <>
            <div className="overflow-x-auto rounded-card border border-border bg-surface">
              <table aria-label="Clients" className="w-full text-start text-label text-ink">
                <thead className="bg-surface-soft text-ink-muted-on-soft"><tr>
                  {["Name", "Kind", "Stage", "Status", "Support policy", "Contract end"].map((label) =>
                    <th key={label} scope="col" className="px-4 py-3 text-start font-medium">{label}</th>)}
                </tr></thead>
                <tbody className="divide-y divide-border">{rows.map((client) => (
                  <tr key={client.id}>
                    <th scope="row" className="px-4 py-3 text-start font-medium">
                      <button type="button" className="text-start text-primary hover:underline" onClick={(event) => {
                        opener.current = event.currentTarget;
                        setSelected(client.id);
                      }}>{client.name}</button>
                      <span className="block text-caption font-normal text-ink-muted">{client.slug}</span>
                    </th>
                    <td className="px-4 py-3">{labelOf(KIND_LABELS, client.kind)}</td>
                    <td className="px-4 py-3">{labelOf(STAGE_LABELS, client.stage)}</td>
                    <td className="px-4 py-3"><Badge tone={statusTone(client.status)}>{labelOf(CLIENT_STATUS_LABELS, client.status)}</Badge></td>
                    <td className="px-4 py-3">{labelOf(POLICY_LABELS, client.support_policy)}</td>
                    <td className="px-4 py-3"><Day value={client.contract_end} /></td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
            <Pager label="Client pages" page={page} count={clients.currentData.count} onPage={setPage}
              hasPrevious={Boolean(clients.currentData.previous)} hasNext={Boolean(clients.currentData.next)} />
          </>
        )}
      {selected && <ClientSheet key={selected} id={selected} canManage={canManage} close={() => setSelected("")}
        returnFocus={() => (opener.current?.isConnected ? opener.current : heading.current)?.focus()} />}
    </section>
  );
}
