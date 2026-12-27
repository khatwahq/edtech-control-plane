import type { ReactNode } from "react";

import { useAutoRetry } from "@/features/finance/expenses/useExpenseData";
import { ErrorBanner } from "@/features/finance/expenses/states";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { ReportSkeleton } from "./ReportStates";

/** The body of a report: the skeleton, the error with "Try again" (it also tries by itself), or the numbers. Old numbers never stay under a new filter. */
export function ReportBody<T>({ query, children }: { query: { isError: boolean; currentData?: T; refetch: () => unknown }; children: (data: T) => ReactNode }) {
  const tx = useBoardText();
  useAutoRetry(query.isError, () => void query.refetch());
  if (query.isError) return <ErrorBanner title={tx("We could not load this report")} since={null} retrying onRetry={() => void query.refetch()} />;
  if (!query.currentData) return <ReportSkeleton text={tx("Getting the numbers…")} />;
  return <>{children(query.currentData)}</>;
}
