import { Navigate, useParams, useSearchParams } from "react-router";

import { clientFinanceReaders, clientReaders } from "@/components/layout/navigation";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";

import { ClientFinancePage } from "./ClientFinancePage";

/** What the Money tab of the client's page now shows. The other tabs (terms and versions, plan, servers, releases, transactions) have no other place yet. */
const MOVED = [null, "invoices", "payments"];

/**
 * `/finance/contracts/:clientId`: someone who reads clients lands on the client's Money tab, with the same invoice open.
 * Someone with a finance permission alone cannot open a client's page, so they keep this one.
 */
export function ClientFinanceRoute() {
  const { clientId = "" } = useParams();
  const [params] = useSearchParams();
  const me = useMe();
  const reads = (keys: string[]) => keys.some((key) => hasPermission(me, key));
  if (!MOVED.includes(params.get("tab")) || !reads(clientReaders) || !reads(clientFinanceReaders)) return <ClientFinancePage />;
  const invoice = params.get("invoice");
  return <Navigate replace to={`/clients/${encodeURIComponent(clientId)}?tab=money${invoice ? `&invoice=${encodeURIComponent(invoice)}` : ""}`} />;
}
