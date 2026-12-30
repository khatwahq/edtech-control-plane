import { SheetContent } from "@/components/ui/sheet";
import { ArrowRight } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import { toast } from "sonner";

import { Badge } from "@/components/ui/badge";
import { Day } from "@/components/ui/day";
import { Button } from "@/components/ui/button";
import { ConfirmAction } from "@/components/ui/confirm-action";
import { Dialog, DialogDescription, DialogTitle } from "@/components/ui/dialog";
import { FormError } from "@/components/ui/field";
import { LabeledSelect } from "@/components/ui/select-field";
import { QueryError } from "@/components/ui/query-error";
import { Spinner } from "@/components/ui/spinner";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { describeApiError } from "@/lib/api/errorMessages";
import type { ApiError } from "@/lib/api/errors";
import { formatExact } from "@/lib/datetime";

import {
  type ClientChoice,
  type Server,
  useGetServerQuery,
  useUpdateServerMutation,
  useArchiveServerMutation,
} from "./fleetApi";
import { SelectableValue } from "./SelectableValue";
import { HostHold } from "./HostHold";
import { HostKeyDialog } from "./HostKeyDialog";
import { hostAccess, isOwner } from "./hostRules";
import { HostWarning } from "./HostWarning";
import { SERVER_STATUS_LABELS, labelOf } from "./labels";
import { InstalledSection } from "./ReleaseLinks";
import { ServerEditor } from "./ServerForm";
import { BusinessSource } from "./BusinessSource";
import { ReportTokens } from "./ReportTokens";
import { ReportKeys } from "./ReportKeys";
import { REPORT_KEY_READERS } from "./reportKeysApi";
import { CostEditor, EndMaintenance, StartMaintenance } from "./ServerOps";
import { PanelEndpoints } from "./PanelEndpoints";
import { PrepareServer } from "./PrepareServer";

/** Servers that may hold panel endpoints (deployments.prechecks.IN_SERVICE). */
const IN_SERVICE = ["provisioned", "ready", "maintenance"];

const isLive = (client?: ClientChoice) =>
  client?.stage === "live" && client.status === "active";

function statusTone(status: string) {
  return status === "ready"
    ? "success"
    : status === "provisioned" || status === "maintenance"
      ? "silver"
      : status === "planned"
        ? "orange"
        : "secondary";
}

function Detail({
  label,
  children,
}: {
  label: string;
  children: React.ReactNode;
}) {
  return (
    <div className="grid grid-cols-3 gap-2 py-1.5">
      <dt className="text-gray-500">{label}</dt>
      <dd className="col-span-2 break-words text-gray-900">{children}</dd>
    </div>
  );
}

function Assignment({
  server,
  clients,
}: {
  server: Server;
  clients?: Map<string, ClientChoice>;
}) {
  const [update] = useUpdateServerMutation();
  // The client chosen and the server's version when it was chosen: a change that arrives afterwards makes the server
  // refuse the assignment (409) instead of applying it to a state the person did not see.
  const [chosen, setChosen] = useState({ client: "", version: server.version });
  const [error, setError] = useState<unknown>(null);
  const current = server.client ? clients?.get(server.client) : undefined;
  const live = isLive(current);
  const choices = clients
    ? [...clients.values()].filter(
        (client) => client.status !== "archived" && client.id !== server.client,
      )
    : [];

  async function assign() {
    setError(null);
    const result = await update({
      id: server.id,
      version: chosen.version,
      client: chosen.client,
    });
    if (!result.error) {
      setChosen({ client: "", version: result.data.version });
      toast.success("Server assigned.");
      return;
    }
    setError(result.error);
    // changed meanwhile: the panel now shows the server as it is; assigning again is a new decision on that version
    const stale = result.error as Partial<ApiError>;
    if (stale.code === "stale_version" && stale.version !== undefined)
      setChosen({ client: "", version: stale.version });
  }

  return (
    <section
      aria-labelledby="assignment-heading"
      className="space-y-3 border-t border-border pt-4"
    >
      <h3
        id="assignment-heading"
        className="text-base font-semibold text-gray-900"
      >
        Client
      </h3>
      <p className="text-xs text-gray-500">
        A server belongs to one client or to none (inventory), and only to a
        client that is not archived. A live client&apos;s server cannot be taken
        away until the client is suspended or archived.
      </p>
      {live && (
        <p
          role="note"
          className="rounded-md border border-blue-200 bg-blue-50 p-3 text-sm text-gray-900"
        >
          {server.client_name} is live: suspend or archive the client before
          unassigning this server.
        </p>
      )}
      {server.client && (
        <ConfirmAction
          trigger="Unassign"
          title={`Take ${server.label} away from its client?`}
          confirmLabel="Unassign"
          success="Server unassigned."
          description={
            <p>
              The server goes back to inventory. The server refuses this while
              the client is live.
            </p>
          }
          version={server.version}
          run={(version) => update({ id: server.id, version, client: null })}
        />
      )}
      {clients ? (
        <div className="flex items-end gap-2">
          <div className="flex-1">
            <LabeledSelect
              label={
                server.client ? "Move to another client" : "Assign to a client"
              }
              value={chosen.client}
              onValueChange={(client) =>
                setChosen({ client, version: server.version })
              }
              options={[
                { value: "", label: "Choose a client" },
                ...choices.map((client) => ({
                  value: client.id,
                  label: client.name,
                })),
              ]}
            />
          </div>
          <Button disabled={!chosen.client} onClick={() => void assign()}>
            Assign
          </Button>
        </div>
      ) : (
        <p className="text-xs text-gray-500">
          You need clients.view to choose a client.
        </p>
      )}
      <FormError message={error ? describeApiError(error) : null} />
    </section>
  );
}

/** A server's details and every action on it, in a side sheet, until the server page (board Server-page) has them. */
export function ServerSheet({
  id,
  clients,
  readsClients,
  close,
  returnFocus,
}: {
  id: string;
  clients?: Map<string, ClientChoice>;
  readsClients: boolean;
  close: () => void;
  returnFocus: () => void;
}) {
  const me = useMe();
  const canManage = hasPermission(me, "servers.manage");
  const seesCosts = hasPermission(me, "servers.costs");
  const holdsSecrets = hasPermission(me, "servers.secrets");
  const readsReportKeys = isOwner(me) || REPORT_KEY_READERS.some((code) => hasPermission(me, code));
  const { currentData: server, error, refetch } = useGetServerQuery(id);
  const [archive] = useArchiveServerMutation();
  const client = server?.client ? clients?.get(server.client) : undefined;
  // Choosing a client to assign needs a client reader (the server checks it again); the names come to every reader.
  const assignable = readsClients ? clients : undefined;
  const access = server ? hostAccess(me, server) : "read_only";
  const open = server && !server.archived_at;
  return (
    <Dialog
      open
      onOpenChange={(next) => {
        if (!next) close();
      }}
    >
      <SheetContent
        className="overflow-y-auto sm:max-w-xl"
        onCloseAutoFocus={(event) => {
          event.preventDefault();
          returnFocus();
        }}
      >
        <DialogTitle className="break-words pe-8">
          {server?.label ?? "Server details"}
        </DialogTitle>
        <DialogDescription>
          {server
            ? `${server.provider || "No provider"} · ${server.region || "no region"}`
            : "Server details"}
        </DialogDescription>
        {error ? (
          <QueryError
            title="Could not load this server"
            error={error}
            retry={refetch}
          />
        ) : !server ? (
          <Spinner />
        ) : (
          <div className="mt-4 space-y-4">
            <HostHold server={server} />
            <dl className="divide-y divide-border text-sm">
              <Detail label="Status">
                <Badge variant={statusTone(server.status)}>
                  {labelOf(SERVER_STATUS_LABELS, server.status)}
                </Badge>
                {server.archived_at && (
                  <>
                    {" "}
                    <Badge variant="secondary">Archived</Badge>
                  </>
                )}
              </Detail>
              <Detail label="Client">
                {server.client ? server.client_name : "None (inventory)"}
              </Detail>
              {server.client && (
                <Detail label="Business numbers">
                  <BusinessSource server={server} canManage={canManage} />
                </Detail>
              )}
              {server.maintenance && (
                <Detail label="Maintenance">
                  {server.maintenance.reason} · until{" "}
                  <time dateTime={server.maintenance.planned_end}>
                    {formatExact(server.maintenance.planned_end)}
                  </time>
                </Detail>
              )}
              <Detail label="Provider reference">
                <span dir="ltr">{server.provider_ref || "—"}</span>
              </Detail>
              <Detail label="Plan">{server.plan || "—"}</Detail>
              {seesCosts && (
                <Detail label="Cost">
                  {server.cost_amount != null
                    ? `${server.cost_amount} ${server.cost_currency} per ${server.cost_period}`
                    : "—"}
                </Detail>
              )}
              <Detail label="Operating system">{server.os || "—"}</Detail>
              <Detail label="Size">
                {[
                  server.vcpu && `${server.vcpu} vCPU`,
                  server.ram_mb && `${server.ram_mb} MB RAM`,
                  server.disk_gb && `${server.disk_gb} GB disk`,
                ]
                  .filter(Boolean)
                  .join(" · ") || "—"}
              </Detail>
              <Detail label="Renewal">
                <Day value={server.renewal_date} />
              </Detail>
              <Detail label="Notes">
                <span className="whitespace-pre-wrap">
                  {server.notes || "—"}
                </span>
              </Detail>
              <Detail label="Version">{server.version}</Detail>
            </dl>
            <section
              aria-labelledby="host-heading"
              className="space-y-3 border-t border-border pt-4"
            >
              <h3
                id="host-heading"
                className="text-base font-semibold text-gray-900"
              >
                Address and SSH host key
              </h3>
              <dl className="divide-y divide-border text-sm">
                <Detail label="Address">
                  <SelectableValue value={server.address} label="Address" />
                </Detail>
                <Detail label="Host-key fingerprint (public)">
                  <SelectableValue
                    value={server.ssh_host_key_fingerprint}
                    label="Fingerprint"
                  />
                </Detail>
              </dl>
              {access === "step_up" && (
                <>
                  <HostWarning />
                  <HostKeyDialog server={server} />
                </>
              )}
              {access === "read_only" && (
                <p className="text-xs text-gray-500">
                  {server.archived_at || server.status === "decommissioned"
                    ? "An archived or decommissioned server's address and host key cannot change."
                    : "Read only: only someone with servers.set_host_key can change these, with a fresh authenticator code."}
                </p>
              )}
            </section>
            {isOwner(me) && open && (server.status === "planned" || server.status === "provisioned") && (
              <section aria-labelledby="prepare-heading" className="space-y-2 border-t border-border pt-4">
                <h3 id="prepare-heading" className="text-base font-semibold text-gray-900">Prepare the server</h3>
                <p className="text-xs text-gray-500">
                  Owners only. Runs the platform&apos;s setup on a new server as root, once: the deploy user and its key,
                  the folders and the deploy tools. Then the panel removes its own root key.
                </p>
                <PrepareServer server={server} />
              </section>
            )}
            {isOwner(me) && open && server.client && !server.archived_at && IN_SERVICE.includes(server.status) && (
              <section aria-labelledby="endpoints-heading" className="space-y-2 border-t border-border pt-4">
                <h3 id="endpoints-heading" className="text-base font-semibold text-gray-900">Panel endpoints</h3>
                <p className="text-xs text-gray-500">
                  Owners only. Where this server pulls its images from and where its reporting agent reports to. After
                  the panel moves, point every server at it from here.
                </p>
                <PanelEndpoints serverId={server.id} />
              </section>
            )}
            <InstalledSection server={server} canManage={canManage} />
            <ReportTokens server={server} canChange={holdsSecrets} />
            {readsReportKeys && <ReportKeys serverId={server.id} />}
            <section aria-labelledby="status-link-heading" className="space-y-2 border-t border-border pt-4">
              <h3 id="status-link-heading" className="text-base font-semibold text-gray-900">System status</h3>
              <p className="text-xs text-gray-500">Live values, history, slowest routes, backups and the alert limits.</p>
              <Link to={`/fleet/servers/${encodeURIComponent(server.id)}/status`}
                className="inline-flex items-center gap-1 text-sm font-medium text-primary-text hover:underline">
                Open the system status<ArrowRight aria-hidden="true" className="h-4 w-4" />
              </Link>
            </section>
            {canManage && open && server.status !== "decommissioned" && (
              <Assignment server={server} clients={assignable} />
            )}
            {(canManage || seesCosts) && (
              <div className="flex flex-wrap gap-2 border-t border-border pt-4">
                {seesCosts && open && <CostEditor server={server} />}
                {canManage && open && server.status === "ready" && (
                  <StartMaintenance server={server} />
                )}
                {canManage && open && server.status === "maintenance" && (
                  <EndMaintenance server={server} />
                )}
              </div>
            )}
            {canManage && (
              <div className="flex flex-wrap gap-2 border-t border-border pt-4">
                {open && (
                  <ServerEditor server={server} liveClient={isLive(client)} />
                )}
                {server.archived_at ? (
                  <ConfirmAction
                    trigger="Restore"
                    title={`Restore ${server.label}?`}
                    confirmLabel="Restore server"
                    success="Server restored."
                    description={
                      <p>
                        The server comes back with its status, client and host
                        details as they were.
                      </p>
                    }
                    version={server.version}
                    run={(version) =>
                      archive({ id: server.id, version, restore: true })
                    }
                  />
                ) : (
                  <ConfirmAction
                    trigger="Archive"
                    danger
                    title={`Archive ${server.label}?`}
                    confirmLabel="Archive server"
                    success="Server archived."
                    description={
                      <>
                        <p>
                          An archived server is kept for history and hidden from
                          the default list. Nothing is deleted, and it can be
                          restored.
                        </p>
                        {isLive(client) && (
                          <p>
                            Its client is live: the server refuses this until
                            the client is suspended or archived.
                          </p>
                        )}
                      </>
                    }
                    version={server.version}
                    run={(version) => archive({ id: server.id, version })}
                  />
                )}
              </div>
            )}
          </div>
        )}
      </SheetContent>
    </Dialog>
  );
}
