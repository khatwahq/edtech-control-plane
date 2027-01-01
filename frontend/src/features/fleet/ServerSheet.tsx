import { ArrowRight } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import { toast } from "sonner";

import { Day } from "@/components/ui/day";
import { Button } from "@/components/ui/button";
import { ConfirmAction } from "@/components/ui/confirm-action";
import { Dialog } from "@/components/ui/dialog";
import { FormError } from "@/components/ui/field";
import { SheetBody, SheetFrame } from "@/components/ui/form-sheet";
import { LabeledSelect } from "@/components/ui/select-field";
import { QueryError } from "@/components/ui/query-error";
import { Spinner } from "@/components/ui/spinner";
import { type BadgeTone, StatusBadge } from "@/components/ui/status-badge";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { ServerKeysCard } from "@/features/server-access/ServerKeysCard";
import { useT } from "@/i18n";
import { describeApiError } from "@/lib/api/errorMessages";
import type { ApiError } from "@/lib/api/errors";
import { formatExactIn } from "@/lib/datetime";
import { useFilledBoardText } from "@/pages/designV2/useBoardText";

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
import { Code, Fact, Facts, Part, PartNote } from "./sheetParts";

/** Servers that run: they may hold panel endpoints (deployments.prechecks.IN_SERVICE) and people's SSH keys. */
const IN_SERVICE = ["provisioned", "ready", "maintenance"];

const isLive = (client?: ClientChoice) =>
  client?.stage === "live" && client.status === "active";

const STATUS_TONE: Record<string, BadgeTone> = { ready: "ok", provisioned: "blue", maintenance: "warn", planned: "neutral", decommissioned: "neutral" };

function Assignment({
  server,
  clients,
}: {
  server: Server;
  clients?: Map<string, ClientChoice>;
}) {
  const fill = useFilledBoardText();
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
      toast.success(fill("Server assigned."));
      return;
    }
    setError(result.error);
    // changed meanwhile: the panel now shows the server as it is; assigning again is a new decision on that version
    const stale = result.error as Partial<ApiError>;
    if (stale.code === "stale_version" && stale.version !== undefined)
      setChosen({ client: "", version: stale.version });
  }

  return (
    <Part id="assignment" title={fill("Client")}
      hint={fill("A server belongs to one client or to none (inventory), and only to a client that is not archived. A live client's server cannot be taken away until the client is suspended or archived.")}>
      {live && (
        <PartNote tone="info"><p className="m-0">{fill("{name} is live: suspend or archive the client before unassigning this server.", { name: server.client_name ?? "" })}</p></PartNote>
      )}
      {server.client && (
        <div><ConfirmAction
          trigger="Unassign"
          title={fill("Take {name} away from its client?", { name: server.label })}
          confirmLabel="Unassign"
          success="Server unassigned."
          description={<p>{fill("The server goes back to inventory. The server refuses this while the client is live.")}</p>}
          version={server.version}
          run={(version) => update({ id: server.id, version, client: null })}
        /></div>
      )}
      {clients ? (
        <div className="flex items-end gap-2">
          <div className="min-w-0 flex-1">
            <LabeledSelect
              label={fill(server.client ? "Move to another client" : "Assign to a client")}
              value={chosen.client}
              onValueChange={(client) => setChosen({ client, version: server.version })}
              options={[{ value: "", label: fill("Choose a client") }, ...choices.map((client) => ({ value: client.id, label: client.name }))]}
            />
          </div>
          <Button disabled={!chosen.client} onClick={() => void assign()}>{fill("Assign · control")}</Button>
        </div>
      ) : (
        <p className="m-0 text-[12.5px] text-t3">{fill("You need clients.view to choose a client.")}</p>
      )}
      <FormError message={error ? fill(describeApiError(error)) : null} />
    </Part>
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
  const fill = useFilledBoardText();
  const { language } = useT();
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
  const size = server && [
    server.vcpu && fill("{n} vCPU", { n: server.vcpu }), server.ram_mb && fill("{n} MB RAM", { n: server.ram_mb }), server.disk_gb && fill("{n} GB disk", { n: server.disk_gb }),
  ].filter(Boolean).join(" · ");
  return (
    <Dialog open onOpenChange={(next) => { if (!next) close(); }}>
      <SheetFrame title={server?.label ?? fill("Server details")} description={fill("Server details")}
        onCloseAutoFocus={(event) => { event.preventDefault(); returnFocus(); }}>
        <SheetBody>
          {error ? <QueryError title={fill("Could not load this server")} error={error} retry={refetch} /> : !server ? <Spinner /> : (
            <>
              <HostHold server={server} />
              <Facts>
                <Fact label={fill("Status")}>
                  <span className="flex flex-wrap gap-1.5">
                    <StatusBadge tone={STATUS_TONE[server.status]}>{fill(labelOf(SERVER_STATUS_LABELS, server.status))}</StatusBadge>
                    {server.archived_at && <StatusBadge>{fill("Archived")}</StatusBadge>}
                  </span>
                </Fact>
                <Fact label={fill("Client")}>{server.client ? <span dir="auto">{server.client_name}</span> : fill("None (inventory)")}</Fact>
                {server.client && <Fact label={fill("Business numbers")}><BusinessSource server={server} canManage={canManage} /></Fact>}
                {server.maintenance && (
                  <Fact label={fill("Maintenance")}>
                    {fill("{reason} · until {time}", { reason: server.maintenance.reason, time: formatExactIn(server.maintenance.planned_end, language) })}
                  </Fact>
                )}
                <Fact label={fill("Provider")}><span dir="auto">{server.provider || fill("No provider")}</span></Fact>
                <Fact label={fill("Region")}><span dir="auto">{server.region || fill("no region")}</span></Fact>
                <Fact label={fill("Provider reference")}>{server.provider_ref ? <Code>{server.provider_ref}</Code> : "—"}</Fact>
                <Fact label={fill("Plan")}><span dir="auto">{server.plan || "—"}</span></Fact>
                {seesCosts && (
                  <Fact label={fill("Cost")}>
                    {server.cost_amount != null ? fill(server.cost_period === "year" ? "{amount} per year" : "{amount} per month", { amount: `${server.cost_amount} ${server.cost_currency}` }) : "—"}
                  </Fact>
                )}
                <Fact label={fill("Operating system")}><span dir="auto">{server.os || "—"}</span></Fact>
                <Fact label={fill("Size")}>{size || "—"}</Fact>
                <Fact label={fill("Renewal")}><Day value={server.renewal_date} /></Fact>
                <Fact label={fill("Notes")}><span dir="auto" className="whitespace-pre-wrap">{server.notes || "—"}</span></Fact>
              </Facts>
              <Part id="host" title={fill("Address and SSH host key")}>
                <Facts>
                  <Fact label={fill("Address")}><SelectableValue value={server.address} label={fill("Address")} /></Fact>
                  <Fact label={fill("Host-key fingerprint (public)")}><SelectableValue value={server.ssh_host_key_fingerprint} label={fill("Host-key fingerprint (public)")} /></Fact>
                </Facts>
                {access === "step_up" && <><HostWarning /><div><HostKeyDialog server={server} /></div></>}
                {access === "read_only" && (
                  <p className="m-0 text-[12.5px] leading-[1.6] text-t3">
                    {fill(server.archived_at || server.status === "decommissioned"
                      ? "An archived or decommissioned server's address and host key cannot change."
                      : "Read only: only someone with servers.set_host_key can change these, with a fresh authenticator code.")}
                  </p>
                )}
              </Part>
              {isOwner(me) && open && (server.status === "planned" || server.status === "provisioned") && (
                <Part id="prepare" title={fill("Prepare the server")}
                  hint={fill("Owners only. Runs the platform's setup on a new server as root, once: the deploy user and its key, the folders and the deploy tools. Then the panel removes its own root key.")}>
                  <div><PrepareServer server={server} /></div>
                </Part>
              )}
              {isOwner(me) && open && server.client && IN_SERVICE.includes(server.status) && (
                <Part id="endpoints" title={fill("Panel endpoints")}
                  hint={fill("Owners only. Where this server pulls its images from and where its reporting agent reports to. After the panel moves, point every server at it from here.")}>
                  <PanelEndpoints serverId={server.id} />
                </Part>
              )}
              {hasPermission(me, "servers.access.manage") && open && IN_SERVICE.includes(server.status) && <ServerKeysCard server={server} />}
              <InstalledSection server={server} canManage={canManage} />
              <ReportTokens server={server} canChange={holdsSecrets} />
              {readsReportKeys && <ReportKeys serverId={server.id} />}
              <Part id="status-link" title={fill("System status")} hint={fill("Live values, history, slowest routes, backups and the alert limits.")}>
                <Link to={`/fleet/servers/${encodeURIComponent(server.id)}/status`} className="inline-flex items-center gap-1 self-start text-[13px] font-medium text-primary-text hover:underline">
                  {fill("Open the system status")}<ArrowRight aria-hidden="true" strokeWidth={1.75} className="size-3.5 rtl:-scale-x-100" />
                </Link>
              </Part>
              {canManage && open && server.status !== "decommissioned" && <Assignment server={server} clients={assignable} />}
              {(canManage || (seesCosts && open)) && (
                <div className="flex flex-wrap gap-2 border-t border-line pt-[18px]">
                  {seesCosts && open && <CostEditor server={server} />}
                  {canManage && open && server.status === "ready" && <StartMaintenance server={server} />}
                  {canManage && open && server.status === "maintenance" && <EndMaintenance server={server} />}
                  {canManage && open && <ServerEditor server={server} liveClient={isLive(client)} />}
                  {canManage && (server.archived_at ? (
                    <ConfirmAction
                      trigger="Restore"
                      title={fill("Restore {name}?", { name: server.label })}
                      confirmLabel="Restore server"
                      success="Server restored."
                      description={<p>{fill("The server comes back with its status, client and host details as they were.")}</p>}
                      version={server.version}
                      run={(version) => archive({ id: server.id, version, restore: true })}
                    />
                  ) : (
                    <ConfirmAction
                      trigger="Archive"
                      danger
                      title={fill("Archive {name}?", { name: server.label })}
                      confirmLabel="Archive server"
                      success="Server archived."
                      description={
                        <>
                          <p>{fill("An archived server is kept for history and hidden from the default list. Nothing is deleted, and it can be restored.")}</p>
                          {isLive(client) && <p>{fill("Its client is live: the server refuses this until the client is suspended or archived.")}</p>}
                        </>
                      }
                      version={server.version}
                      run={(version) => archive({ id: server.id, version })}
                    />
                  ))}
                </div>
              )}
            </>
          )}
        </SheetBody>
      </SheetFrame>
    </Dialog>
  );
}
