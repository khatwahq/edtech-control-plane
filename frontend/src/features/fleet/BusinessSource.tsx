import { ConfirmAction } from "@/components/ui/confirm-action";

import { type Server, useSetBusinessSourceMutation } from "./fleetApi";

/**
 * Whether this server's reported business numbers count for its client (design/observability.md §7.3): only the
 * client's business source does, so nothing is counted twice. The panel sets it when the client has exactly one ready
 * server (and clears it when that server is retired); with servers.manage another usable server of the client can
 * take over, on the client's version.
 * The numbers themselves are never shown here: they need clients.business_metrics (decision 21).
 */
export function BusinessSource({ server, canManage }: { server: Server; canManage: boolean }) {
  const [setSource] = useSetBusinessSourceMutation();
  const usable = !server.archived_at && server.status !== "decommissioned";
  const clientId = server.client;
  const clientVersion = server.client_version;
  return (
    <div className="flex flex-wrap items-center gap-2">
      <span>{server.business_source ? "Counted from this server" : "Not counted from this server"}</span>
      {canManage && clientId && clientVersion != null && !server.business_source && usable && (
        <ConfirmAction
          trigger="Count from this server"
          title={`Count ${server.client_name ?? "the client"}'s business numbers from ${server.label}?`}
          confirmLabel="Count from this server"
          success="Business source changed."
          description={
            <p>
              From the next report, this server's business numbers count for the client, and the current source's stop
              counting. Days already recorded stay as they are.
            </p>
          }
          version={clientVersion}
          run={(version) => setSource({ client: clientId, server: server.id, version })}
        />
      )}
    </div>
  );
}
