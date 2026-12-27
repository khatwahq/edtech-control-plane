import { UserX } from "lucide-react";
import type { ReactNode } from "react";

import { Button } from "@/components/ui/button";
import { useAutoRetry } from "@/features/finance/expenses/useExpenseData";
import { ErrorBanner } from "@/features/finance/expenses/states";
import type { ApiError } from "@/lib/api/errors";
import { useBoardText } from "@/pages/designV2/useBoardText";

import type { ReportFilters } from "../useReportFilters";
import { ReportEmpty, ReportSkeleton } from "./ReportStates";

/**
 * The body of a report: the skeleton, what went wrong, or the numbers. Old numbers never stay under a new filter. It tries again by itself only
 * after a failure that can pass (no answer, 429, 5xx); a refusal stays as it is. A client that is not there (an old link) gives the way back to all.
 */
export function ReportBody<T>({ query, filters, children }: {
  query: { isError: boolean; error?: unknown; currentData?: T; refetch: () => unknown }; filters: Pick<ReportFilters, "client" | "setClient">; children: (data: T) => ReactNode;
}) {
  const tx = useBoardText();
  const error = query.error as Partial<ApiError> | undefined;
  const status = Number(error?.status);
  const refused = query.isError && status >= 400 && status < 500 && status !== 429;
  useAutoRetry(query.isError && !refused, () => void query.refetch());
  if (query.isError && status === 400 && filters.client) {
    return (
      <ReportEmpty icon={UserX} title={tx("This client was not found")} text={tx("The link may be old. The report for all clients is still here.")}>
        <Button size="compact" className="h-7 px-3" onClick={() => filters.setClient("")}>{tx("All clients · report")}</Button>
      </ReportEmpty>
    );
  }
  if (query.isError) return <ErrorBanner title={tx("We could not load this report")} since={null} retrying={!refused} onRetry={() => void query.refetch()} />;
  if (!query.currentData) return <ReportSkeleton text={tx("Getting the numbers…")} />;
  return <>{children(query.currentData)}</>;
}
