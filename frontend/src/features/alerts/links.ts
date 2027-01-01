import { aiReaders, clientFinanceReaders, clientReaders, crmReaders, deployReaders, expenseReaders, financeReaders, releaseReaders, serverReaders } from "@/components/layout/navigation";
import { hasPermission } from "@/features/auth/permissions";
import type { Me } from "@/lib/api/api";

import { isPanelPath } from "./alertsApi";

/** Who the pages an alert leads to are for, as the router asks; the first line that fits decides. */
const READERS: [RegExp, readonly string[]][] = [
  [/^\/(servers|fleet)(\/|$)/, serverReaders],
  [/^\/clients(\/|$)/, clientReaders],
  [/^\/deployments(\/|$)/, deployReaders],
  [/^\/releases(\/|$)/, releaseReaders],
  [/^\/khatwa-ai(\/|$)/, aiReaders],
  [/^\/crm(\/|$)/, crmReaders],
  [/^\/finance\/conflicts\//, ["finance.view"]],
  [/^\/finance\/contracts\//, clientFinanceReaders],
  [/^\/finance\/(expenses|vendors)(\/|$)/, expenseReaders],
  [/^\/finance(\/|$)/, financeReaders],
];

/** An alert's link, when it is a page of this panel that this person may open; else "". */
export function openableLink(me: Me | undefined, link: string | undefined): string {
  if (!isPanelPath(link)) return "";
  const readers = READERS.find(([path]) => path.test(link))?.[1];
  return !readers || readers.some((key) => hasPermission(me, key)) ? link : "";
}
