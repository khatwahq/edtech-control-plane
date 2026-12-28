import { Link } from "react-router";

import { crmReaders } from "@/components/layout/navigation";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { useGetProspectByClientQuery } from "./crmApi";

/**
 * "Sales history" on a client's page (PR C6; docs/design/crm.md §2.5): a link to the lead the client was converted
 * from, its sheet with the whole sales timeline. Asked for only by a CRM reader, and shown only when the server finds
 * that lead among the ones the reader may see (404 otherwise: no lead, or not theirs, said the same way).
 */
export function SalesHistoryLink({ clientId }: { clientId: string }) {
  const me = useMe();
  const tx = useBoardText();
  const reads = crmReaders.some((key) => hasPermission(me, key));
  const lead = useGetProspectByClientQuery(clientId, { skip: !reads }).currentData;
  if (!reads || !lead) return null;
  return (
    <Link to={`/crm/leads/${encodeURIComponent(lead.id)}`} className="text-[13px] font-medium text-primary-text hover:underline">
      {tx("Sales history")}
    </Link>
  );
}
