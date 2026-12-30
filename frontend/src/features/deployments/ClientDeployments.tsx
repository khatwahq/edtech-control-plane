import { QueryError } from "@/components/ui/query-error";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import type { ClientDetail } from "@/features/fleet/fleetApi";
import { serverReaders } from "@/components/layout/navigation";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { DeployDialog } from "./DeployDialog";
import { useGetClientDeploymentsQuery } from "./deploymentsApi";
import { DeploymentsTable } from "./DeploymentsPage";
import { permissionFor } from "./logic";

/**
 * The client sheet's Deployments tab (deploy.uat or deploy.live): the client's deployments, newest first, and Deploy
 * for a holder of the permission its stage needs (deploy.live for a live client, deploy.uat otherwise) who can also
 * see servers (the request names them). Hidden otherwise.
 */
export function ClientDeployments({ client }: { client: ClientDetail }) {
  const me = useMe();
  const tx = useBoardText();
  const data = useGetClientDeploymentsQuery(client.id);
  const canDeploy = hasPermission(me, permissionFor(client.stage)) && serverReaders.some((key) => hasPermission(me, key))
    && client.status !== "archived";
  const rows = (data.currentData?.results ?? []).flatMap((job) => job.deployments);
  return (
    <section aria-labelledby="client-deployments-heading" className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 id="client-deployments-heading" className="m-0 text-[14px] font-semibold text-t1">{tx("Deployments")}</h3>
        {canDeploy && (
          <DeployDialog client={client} releases={data.currentData?.eligible_releases} warnings={data.currentData?.server_warnings} />
        )}
      </div>
      <DeploymentsTable
        compact
        rows={rows}
        loading={!data.currentData && !data.isError}
        fetching={data.isFetching}
        error={data.isError && <QueryError title={tx("Could not load this client's deployments")} error={data.error} retry={data.refetch} />}
      />
    </section>
  );
}
