import { useEffect, useMemo } from "react";

import { clientReaders } from "@/components/layout/navigation";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { useGetClientsQuery } from "@/features/fleet/fleetApi";
import type { PeriodParams } from "@/lib/period";

import {
  EXPENSE_MANAGE, EXPENSE_VIEWERS, type ExpenseFilters, useGetExpenseCategoriesQuery, useGetExpenseReportQuery, useGetExpensesQuery, useGetVendorsQuery,
} from "./expensesApi";
import { comparisonSpan, counts, totalIn, perMonth, HOME } from "./expenseMath";

/** What this person may do on the expense pages (UI only: the API checks again). */
export function useExpenseAccess() {
  const me = useMe();
  return { reads: EXPENSE_VIEWERS.some((key) => hasPermission(me, key)), manages: hasPermission(me, EXPENSE_MANAGE, "all"), readsClients: clientReaders.some((key) => hasPermission(me, key)) };
}

/** The clients a cost can be counted on (the filter and the allocation), for a person who may read clients. */
export function useClientOptions() {
  const { readsClients } = useExpenseAccess();
  const query = useGetClientsQuery({ search: "", stage: "", status: "", support_policy: "", kind: "", page: 1, page_size: 200 }, { skip: !readsClients });
  return { clients: query.currentData?.results ?? [], allowed: readsClients };
}

/** The ledger of the shown period, with its report, the filters' options, and the numbers the KPI cards show. */
export function useExpensePage(params: PeriodParams, filters: Omit<ExpenseFilters, keyof PeriodParams>) {
  const list = useGetExpensesQuery({ ...params, ...filters });
  const report = useGetExpenseReportQuery(params);
  const categories = useGetExpenseCategoriesQuery();
  const vendors = useGetVendorsQuery();
  const range = report.currentData?.period;
  const before = range ? comparisonSpan(range.name, range.from, range.to) : null;
  const earlier = useGetExpensesQuery(before ? { period: "custom", from: before.from, to: before.to } : undefined, { skip: !before });

  // the rows the board lists: expenses (a reversal row only cancels one, so it is not listed)
  const rows = useMemo(() => (list.currentData?.results ?? []).filter((row) => row.kind === "expense"), [list.currentData]);
  const kept = useMemo(() => rows.filter(counts), [rows]);
  const kpis = useMemo(() => {
    const total = totalIn(kept);
    const recurring = kept.filter((row) => row.cycle);
    let recurringTotal: number | null = 0;
    for (const row of recurring) {
      const value = perMonth(row);
      if (value === null) { recurringTotal = null; break; }
      recurringTotal += value;
    }
    const byCategory = new Map<string, { name: string; slug: string | null; name_ar: string; sum: number }>();
    let complete = true;
    for (const row of kept) {
      const value = totalIn([row]);
      if (value === null) { complete = false; continue; }
      const key = row.category.id;
      const entry = byCategory.get(key) ?? { name: row.category.name, slug: row.category.slug, name_ar: row.category.name_ar, sum: 0 };
      entry.sum += value;
      byCategory.set(key, entry);
    }
    const biggest = [...byCategory.values()].sort((a, b) => b.sum - a.sum)[0];
    const previous = earlier.currentData ? totalIn(earlier.currentData.results.filter((row) => row.kind === "expense" && counts(row))) : null;
    return { total, recurringTotal, biggest: complete ? biggest : undefined, previous, before };
  }, [kept, earlier.currentData, before]);
  return { list, report, categories, vendors, rows, kept, kpis, range, earlier };
}

/** A failed read tries again by itself after `seconds`, as the board's error banner says ("Trying again by itself in 10 seconds…"). */
export function useAutoRetry(failed: boolean, retry: () => void, seconds = 10) {
  useEffect(() => {
    if (!failed) return;
    const timer = window.setTimeout(retry, seconds * 1000);
    return () => window.clearTimeout(timer);
  }, [failed, retry, seconds]);
}

export { HOME };
