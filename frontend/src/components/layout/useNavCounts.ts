import { useGetAlertsQuery } from "@/features/alerts/alertsApi";
import { hasPermission } from "@/features/auth/permissions";
import { useGetProspectCountsQuery } from "@/features/crm/crmApi";
import { useGetClientsQuery, useGetServersQuery } from "@/features/fleet/fleetApi";
import type { Me } from "@/lib/api/api";

import { alertPageReaders, clientReaders, crmReaders, serverReaders } from "./navigation";

const holdsAny = (me: Me, keys: string[]) => keys.some((key) => hasPermission(me, key));

/**
 * The numbers beside Inbox, Clients, Leads and Servers in the sidebar, from the list endpoints the pages already use (one row
 * asked for, the total read): open alerts, clients, open leads and servers. Each is asked for only by someone who may open that
 * page; an unanswered or failed count shows nothing, never a made-up number. Keyed by the entry's path.
 */
export function useNavCounts(me: Me): Record<string, number | undefined> {
  const alerts = useGetAlertsQuery({ search: "", state: "open", severity: "", page: 1, page_size: 1 }, { skip: !holdsAny(me, alertPageReaders) });
  const clients = useGetClientsQuery({ search: "", stage: "", status: "", support_policy: "", kind: "", page: 1, page_size: 1 }, { skip: !holdsAny(me, clientReaders) });
  const leads = useGetProspectCountsQuery({}, { skip: !holdsAny(me, crmReaders) });
  const servers = useGetServersQuery({ search: "", status: "", provider: "", assigned: "", client: "", archived: "", page: 1, page_size: 1 }, { skip: !holdsAny(me, serverReaders) });
  return {
    "/alerts": alerts.currentData?.count,
    "/clients": clients.currentData?.count,
    "/crm/leads": leads.currentData?.open,
    "/servers": servers.currentData?.count,
  };
}
