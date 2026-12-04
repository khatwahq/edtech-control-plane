import { Server as ServerIcon } from "lucide-react";
import { useRef, useState } from "react";
import { toast } from "sonner";

import { Badge, Day } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ConfirmAction } from "@/components/ui/confirm-action";
import { Dialog, DialogContent, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { EmptyState } from "@/components/ui/empty-state";
import { FilterForm, type FilterField } from "@/components/ui/filter-form";
import { Field, FormError, Select } from "@/components/ui/input";
import { Pager } from "@/components/ui/pager";
import { QueryError } from "@/components/ui/query-error";
import { TableSkeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { clientReaders } from "@/components/layout/navigation";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { describeApiError } from "@/lib/api/errorMessages";
import type { ApiError } from "@/lib/api/errors";
import { useFilterSet } from "@/lib/useFilterSet";
import { useUrlFilter } from "@/lib/useUrlFilters";

import { type ClientChoice, type Server, useGetClientChoicesQuery, useGetServerQuery, useGetServersQuery, useUpdateServerMutation, useArchiveServerMutation } from "./fleetApi";
import { HostKeyDialog } from "./HostKeyDialog";
import { hostAccess } from "./hostRules";
import { HostWarning } from "./HostWarning";
import { SERVER_STATUS_LABELS, labelOf, options } from "./labels";
import { InstalledSection } from "./ReleaseLinks";
import { ServerEditor } from "./ServerForm";

const FILTERS = ["search", "status", "provider", "assigned", "client", "archived"] as const;
type FilterName = (typeof FILTERS)[number];

const isLive = (client?: ClientChoice) => client?.stage === "live" && client.status === "active";

function statusTone(status: string) {
  return status === "ready" ? "success" : status === "provisioned" ? "info" : status === "planned" ? "warning" : "muted";
}

function Detail({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="grid grid-cols-3 gap-2 py-1.5">
      <dt className="text-ink-muted">{label}</dt>
      <dd className="col-span-2 break-words text-ink">{children}</dd>
    </div>
  );
}

function Assignment({ server, clients }: { server: Server; clients?: Map<string, ClientChoice> }) {
  const [update] = useUpdateServerMutation();
  // The client chosen and the server's version when it was chosen: a change that arrives afterwards makes the server
  // refuse the assignment (409) instead of applying it to a state the person did not see.
  const [chosen, setChosen] = useState({ client: "", version: server.version });
  const [error, setError] = useState<unknown>(null);
  const current = server.client ? clients?.get(server.client) : undefined;
  const live = isLive(current);
  const choices = clients ? [...clients.values()].filter((client) => client.status !== "archived" && client.id !== server.client) : [];

  async function assign() {
    setError(null);
    const result = await update({ id: server.id, version: chosen.version, client: chosen.client });
    if (!result.error) {
      setChosen({ client: "", version: result.data.version });
      toast.success("Server assigned.");
      return;
    }
    setError(result.error);
    // changed meanwhile: the panel now shows the server as it is; assigning again is a new decision on that version
    const stale = result.error as Partial<ApiError>;
    if (stale.code === "stale_version" && stale.version !== undefined) setChosen({ client: "", version: stale.version });
  }

  return (
    <section aria-labelledby="assignment-heading" className="space-y-3 border-t border-border pt-4">
      <h3 id="assignment-heading" className="text-body font-semibold text-ink">Client</h3>
      <p className="text-caption text-ink-muted">
        A server belongs to one client or to none (inventory), and only to a client that is not archived. A live
        client&apos;s server cannot be taken away until the client is suspended or archived.
      </p>
      {live && <p role="note" className="rounded-control border border-info bg-info-soft p-3 text-label text-ink">
        {server.client_name} is live: suspend or archive the client before unassigning this server.
      </p>}
      {server.client && (
        <ConfirmAction
          trigger="Unassign" title={`Take ${server.label} away from its client?`} confirmLabel="Unassign" success="Server unassigned."
          description={<p>The server goes back to inventory. The server refuses this while the client is live.</p>}
          version={server.version} run={(version) => update({ id: server.id, version, client: null })}
        />
      )}
      {clients ? (
        <div className="flex items-end gap-2">
          <Field label={server.client ? "Move to another client" : "Assign to a client"}>
            <Select value={chosen.client} onChange={(event) => setChosen({ client: event.target.value, version: server.version })}>
              <option value="">Choose a client</option>
              {choices.map((client) => <option key={client.id} value={client.id}>{client.name}</option>)}
            </Select>
          </Field>
          <Button disabled={!chosen.client} onClick={() => void assign()}>Assign</Button>
        </div>
      ) : <p className="text-caption text-ink-muted">You need clients.view to choose a client.</p>}
      <FormError message={error ? describeApiError(error) : null} />
    </section>
  );
}

function ServerSheet({ id, clients, readsClients, close, returnFocus }: {
  id: string;
  clients?: Map<string, ClientChoice>;
  readsClients: boolean;
  close: () => void;
  returnFocus: () => void;
}) {
  const me = useMe();
  const canManage = hasPermission(me, "servers.manage");
  const { currentData: server, error, refetch } = useGetServerQuery(id);
  const [archive] = useArchiveServerMutation();
  const client = server?.client ? clients?.get(server.client) : undefined;
  // Choosing a client to assign needs a client reader (the server checks it again); the names come to every reader.
  const assignable = readsClients ? clients : undefined;
  const access = server ? hostAccess(me, server) : "read_only";
  const open = server && !server.archived_at;
  return (
    <Dialog open onOpenChange={(next) => { if (!next) close(); }}>
      <DialogContent variant="sheet" className="max-w-xl" onCloseAutoFocus={(event) => { event.preventDefault(); returnFocus(); }}>
        <DialogTitle className="break-words pe-8">{server?.label ?? "Server details"}</DialogTitle>
        <DialogDescription>{server ? `${server.provider || "No provider"} · ${server.region || "no region"}` : "Server details"}</DialogDescription>
        {error ? <QueryError title="Could not load this server" error={error} retry={refetch} /> : !server ? <Spinner /> : (
          <div className="mt-4 space-y-4">
            <dl className="divide-y divide-border text-label">
              <Detail label="Status"><Badge tone={statusTone(server.status)}>{labelOf(SERVER_STATUS_LABELS, server.status)}</Badge>
                {server.archived_at && <> <Badge tone="muted">Archived</Badge></>}</Detail>
              <Detail label="Client">{server.client ? server.client_name : "None (inventory)"}</Detail>
              <Detail label="Operating system">{server.os || "—"}</Detail>
              <Detail label="Size">{[server.vcpu && `${server.vcpu} vCPU`, server.ram_mb && `${server.ram_mb} MB RAM`, server.disk_gb && `${server.disk_gb} GB disk`].filter(Boolean).join(" · ") || "—"}</Detail>
              <Detail label="Renewal"><Day value={server.renewal_date} /></Detail>
              <Detail label="Notes"><span className="whitespace-pre-wrap">{server.notes || "—"}</span></Detail>
              <Detail label="Version">{server.version}</Detail>
            </dl>
            <section aria-labelledby="host-heading" className="space-y-3 border-t border-border pt-4">
              <h3 id="host-heading" className="text-body font-semibold text-ink">Address and SSH host key</h3>
              <dl className="divide-y divide-border text-label">
                <Detail label="Address"><span dir="ltr">{server.address || "—"}</span></Detail>
                <Detail label="Host-key fingerprint (public)"><code dir="ltr" className="break-all">{server.ssh_host_key_fingerprint || "—"}</code></Detail>
              </dl>
              {access === "step_up" && <><HostWarning /><HostKeyDialog server={server} /></>}
              {access === "form" && <p className="text-caption text-ink-muted">While the server is planned, change them with Edit.</p>}
              {access === "read_only" && <p className="text-caption text-ink-muted">
                {server.archived_at || server.status === "decommissioned"
                  ? "An archived or decommissioned server's address and host key cannot change."
                  : "Read only: once a server is provisioned, only someone with servers.set_host_key can change these, with a fresh authenticator code."}
              </p>}
            </section>
            <InstalledSection server={server} canManage={canManage} />
            {canManage && open && server.status !== "decommissioned" && <Assignment server={server} clients={assignable} />}
            {canManage && (
              <div className="flex flex-wrap gap-2 border-t border-border pt-4">
                {open && <ServerEditor server={server} liveClient={isLive(client)} />}
                {server.archived_at ? (
                  <ConfirmAction
                    trigger="Restore" title={`Restore ${server.label}?`} confirmLabel="Restore server" success="Server restored."
                    description={<p>The server comes back with its status, client and host details as they were.</p>}
                    version={server.version} run={(version) => archive({ id: server.id, version, restore: true })}
                  />
                ) : (
                  <ConfirmAction
                    trigger="Archive" danger title={`Archive ${server.label}?`} confirmLabel="Archive server" success="Server archived."
                    description={<>
                      <p>An archived server is kept for history and hidden from the default list. Nothing is deleted, and it can be restored.</p>
                      {isLive(client) && <p>Its client is live: the server refuses this until the client is suspended or archived.</p>}
                    </>}
                    version={server.version} run={(version) => archive({ id: server.id, version })}
                  />
                )}
              </div>
            )}
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}

/** Servers (decision 17): filters in the URL, page-numbered, a side panel with assignment, status and host details. */
export function ServersPage() {
  const me = useMe();
  const canManage = hasPermission(me, "servers.manage");
  const readsClients = clientReaders.some((key) => hasPermission(me, key));
  const { values, page, apply, setPage } = useFilterSet(FILTERS);
  const [selected, setSelected] = useUrlFilter("server", "");
  const servers = useGetServersQuery({ ...values, page });
  // Names, kinds, stages and statuses of the clients that are not archived (/api/clients/choices/, up to 500): for the
  // client filter, the live rule and the assignment picker. A server's own client name comes with the server.
  const choices = useGetClientChoicesQuery();
  const choiceRows = choices.currentData?.results;
  const clients = Array.isArray(choiceRows) ? new Map(choiceRows.map((client) => [client.id, client])) : undefined;
  const opener = useRef<HTMLButtonElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const rows: Server[] = Array.isArray(servers.currentData?.results) ? servers.currentData.results : [];
  const filtered = FILTERS.some((name) => values[name]);
  const fields: FilterField<FilterName>[] = [
    { name: "search", label: "Search", kind: "search", placeholder: "Server label" },
    { name: "status", label: "Status", kind: "select", options: [["", "Any status"], ...options(SERVER_STATUS_LABELS)] },
    { name: "provider", label: "Provider", kind: "search", placeholder: "Exact provider name" },
    { name: "assigned", label: "Assigned", kind: "select", options: [["", "Assigned or not"], ["true", "Assigned to a client"], ["false", "Inventory (no client)"]] },
    ...(clients ? [{ name: "client" as const, label: "Client", kind: "select" as const, options: [["", "Any client"] as [string, string], ...[...clients.values()].map((client): [string, string] => [client.id, client.name])] }] : []),
    { name: "archived", label: "Archived", kind: "select", options: [["", "Not archived"], ["true", "Archived only"], ["all", "Both"]] },
  ];

  return (
    <section className="space-y-5">
      <header className="flex items-center justify-between gap-3">
        <h1 ref={heading} tabIndex={-1} className="text-h3 font-semibold text-ink">Servers</h1>
        {canManage && <ServerEditor clients={readsClients && clients ? [...clients.values()] : undefined} />}
      </header>
      {choices.currentData?.truncated && <p role="note" className="text-caption text-ink-muted">
        Only the first 500 clients are listed in the client choices. Search the Clients page to find the others.
      </p>}
      <FilterForm key={JSON.stringify(values)} label="Filter servers" fields={fields} values={values} apply={apply} />
      {servers.isError ? <QueryError title="Could not load servers" error={servers.error} retry={servers.refetch} />
        : !servers.currentData ? <TableSkeleton label="Loading servers" />
        : !rows.length ? <EmptyState icon={ServerIcon} title={filtered ? "No matching servers" : "No servers yet"} />
        : (
          <>
            <div className="overflow-x-auto rounded-card border border-border bg-surface">
              <table aria-label="Servers" className="w-full text-start text-label text-ink">
                <thead className="bg-surface-soft text-ink-muted-on-soft"><tr>
                  {["Label", "Status", "Client", "Provider", "Address", "Renewal"].map((label) =>
                    <th key={label} scope="col" className="px-4 py-3 text-start font-medium">{label}</th>)}
                </tr></thead>
                <tbody className="divide-y divide-border">{rows.map((server) => (
                  <tr key={server.id}>
                    <th scope="row" className="px-4 py-3 text-start font-medium">
                      <button type="button" className="text-start text-primary hover:underline" onClick={(event) => {
                        opener.current = event.currentTarget;
                        setSelected(server.id);
                      }}>{server.label}</button>
                      {server.archived_at && <span className="ms-2"><Badge tone="muted">Archived</Badge></span>}
                    </th>
                    <td className="px-4 py-3"><Badge tone={statusTone(server.status)}>{labelOf(SERVER_STATUS_LABELS, server.status)}</Badge></td>
                    <td className="px-4 py-3">{server.client_name ?? "—"}</td>
                    <td className="px-4 py-3">{server.provider || "—"}</td>
                    <td className="px-4 py-3" dir="ltr">{server.address || "—"}</td>
                    <td className="px-4 py-3"><Day value={server.renewal_date} /></td>
                  </tr>
                ))}</tbody>
              </table>
            </div>
            <Pager label="Server pages" page={page} count={servers.currentData.count} onPage={setPage}
              hasPrevious={Boolean(servers.currentData.previous)} hasNext={Boolean(servers.currentData.next)} />
          </>
        )}
      {selected && <ServerSheet key={selected} id={selected} clients={clients} readsClients={readsClients} close={() => setSelected("")}
        returnFocus={() => (opener.current?.isConnected ? opener.current : heading.current)?.focus()} />}
    </section>
  );
}
