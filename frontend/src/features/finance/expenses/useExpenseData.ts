import { useEffect, useMemo } from "react";

import { clientReaders } from "@/components/layout/navigation";
import { hasPermission } from "@/features/auth/permissions";
import { useMe } from "@/features/auth/useMe";
import { useGetClientsQuery } from "@/features/fleet/fleetApi";
import type { PeriodParams } from "@/lib/period";

import {
  EXPENSE_MANAGE, EXPENSE_VIEWERS, type ExpenseFilters, type ExpenseReport, useGetExpenseCategoriesQuery, useGetExpenseReportQuery, useGetExpensesQuery, useGetVendorsQuery,
} from "./expensesApi";
import { comparisonSpan, counts, HOME } from "./expenseMath";

/** What this person may do on the expense pages (UI only: the API checks again). */
export function useExpenseAccess() {
  const me = useMe();
  return { reads: EXPENSE_VIEWERS.some((key) => hasPermission(me, key)), manages: hasPermission(me, EXPENSE_MANAGE, "all"), readsClients: clientReaders.some((key) => hasPermission(me, key)) };
}

/** The clients a cost can be counted on (the filter and the allocation), for a person who may read clients. */
export function useClientOptions() {
  const { readsClients } = useExpenseAccess();
  const query = useGetClientsQuery({ search: "", stage: "", status: "", support_policy: "", kind: "", page: 1, page_size: 200 }, { skip: !readsClients });
  return { clients: query.currentData?.results ?? [], allowed: readsClients, loaded: query.currentData !== undefined };
}

/** The report's total in pounds. `rated`: at least one amount has a rate, or nothing is left out; else only the totals per currency say anything. */
export function totalOf(report: ExpenseReport) {
  const { amount_minor, rows_converted, totals_without_rate } = report.converted;
  const complete = totals_without_rate.length === 0;
  return { minor: amount_minor, complete, rated: complete || rows_converted > 0, totals: report.totals };
}

/**
 * The ledger of the shown period with its report, the filters' options, and the figures of the KPI cards. Every figure in
 * pounds is the report's own; nothing is converted here. The card filter is applied to the rows on the page, so that its
 * options stay, and sent to the report.
 */
export function useExpensePage(params: PeriodParams, filters: Omit<ExpenseFilters, keyof PeriodParams>) {
  const { paid_from: paidFrom, ...listed } = filters;
  const list = useGetExpensesQuery({ ...params, ...listed });
  const report = useGetExpenseReportQuery({ ...params, ...filters });
  const categories = useGetExpenseCategoriesQuery();
  const vendors = useGetVendorsQuery();
  const range = report.currentData?.period;
  const before = range ? comparisonSpan(range.name, range.from, range.to) : null;
  const earlier = useGetExpenseReportQuery(before ? { period: "custom", from: before.from, to: before.to, ...filters } : undefined, { skip: !before });

  // the rows the board lists: expenses (a reversal row only cancels one, so it is not listed)
  const rows = useMemo(() => (list.currentData?.results ?? []).filter((row) => row.kind === "expense"), [list.currentData]);
  const shown = useMemo(() => (paidFrom ? rows.filter((row) => row.paid_from === paidFrom) : rows), [rows, paidFrom]);
  const kept = useMemo(() => shown.filter(counts), [shown]);
  const total = report.currentData ? totalOf(report.currentData) : null;
  const past = earlier.currentData ? totalOf(earlier.currentData) : null;
  const biggest = report.currentData?.by_category_converted[0];
  const kpis = {
    total,
    /** how many counted expenses have no rate to pounds, so the total leaves them out */
    withoutRate: kept.filter((row) => !row.converted).length,
    recurring: report.currentData?.recurring,
    biggest: biggest && biggest.amount_minor > 0 ? biggest : undefined,
    // two totals compare only when neither leaves an amount out
    previous: total?.complete && past?.complete ? past.minor : null,
    before,
  };
  return { list, report, categories, vendors, rows, shown, kept, kpis, range };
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
