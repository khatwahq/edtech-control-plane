import { Navigate, useLocation } from "react-router";

import { RequirePermission } from "@/features/auth/RequirePermission";
import { useMe } from "@/features/auth/useMe";

import { REPORT_TABS } from "./paths";

/** /reports: the first report this person may read, with the filters of the link. */
export function ReportsIndex() {
  const me = useMe();
  const { search } = useLocation();
  const first = REPORT_TABS.find((tab) => tab.to && tab.open(me));
  return first?.to ? <Navigate to={`${first.to}${search}`} replace /> : <RequirePermission anyOf={[]}>{null}</RequirePermission>;
}
