import { hasPermission } from "@/features/auth/permissions";
import { useGetProspectCountsQuery } from "@/features/crm/crmApi";
import { useGetClientsQuery, useGetServersQuery } from "@/features/fleet/fleetApi";
import { INBOX_REFRESH, useGetInboxCountsQuery } from "@/features/inbox/inboxApi";
import type { Me } from "@/lib/api/api";

import { INBOX_PATH, alertPageReaders, clientReaders, crmReaders, serverReaders } from "./navigation";

const SERVERS = { search: "", provider: "", assigned: "", client: "", archived: "", page: 1, page_size: 1 };
const holdsAny = (me: Me, keys: string[]) => keys.some((key) => hasPermission(me, key));

/**
 * The numbers beside Inbox, Clients, Leads and Servers in the sidebar, from the list endpoints the pages already use (one row
 * asked for, the total read): my unread messages, clients, open leads and servers. Each is asked for only by someone who may open that
 * page; servers are the ones the Servers page lists, so without the decommissioned ones. An unanswered or failed count shows nothing, never a made-up number. Keyed by the entry's path.
 */
export function useNavCounts(me: Me): Record<string, number | undefined> {
  const inbox = useGetInboxCountsQuery(undefined, { ...INBOX_REFRESH, skip: !holdsAny(me, alertPageReaders) });
  const clients = useGetClientsQuery({ search: "", stage: "", status: "", support_policy: "", kind: "", page: 1, page_size: 1 }, { skip: !holdsAny(me, clientReaders) });
  const leads = useGetProspectCountsQuery({}, { skip: !holdsAny(me, crmReaders) });
  const servers = useGetServersQuery({ ...SERVERS, status: "" }, { skip: !holdsAny(me, serverReaders) }).currentData?.count;
  const ended = useGetServersQuery({ ...SERVERS, status: "decommissioned" }, { skip: !holdsAny(me, serverReaders) }).currentData?.count;
  return {
    [INBOX_PATH]: inbox.currentData?.unread,
    "/clients": clients.currentData?.count,
    "/crm/leads": leads.currentData?.open,
    "/servers": servers === undefined || ended === undefined ? undefined : Math.max(0, servers - ended),
  };
}
