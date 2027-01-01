import { useSearchParams } from "react-router";

import { cairoToday } from "@/lib/datetime";
import { validRange, type PeriodName } from "@/lib/period";

import type { ReportParams } from "./reportsApi";

/** The board's pills. "today" is a custom range of one day for the API, which has no such name. */
export const REPORT_PERIODS = ["today", "7d", "30d", "this_month", "last_month", "this_year", "custom"] as const;
export type ReportPeriod = (typeof REPORT_PERIODS)[number];
const DEFAULT: ReportPeriod = "this_month";

/**
 * The period, the client and "Compare with the period before" of every report, kept in the URL so that a reload, a shared link
 * and a change of tab keep them. What is the default is not written. `query` is what a link to another report carries.
 */
export function useReportFilters() {
  const [search, setSearch] = useSearchParams();
  const named = search.get("period");
  const from = search.get("from") ?? "";
  const to = search.get("to") ?? "";
  const known = REPORT_PERIODS.find((name) => name === named);
  const period: ReportPeriod = !known || (known === "custom" && !validRange(from, to)) ? DEFAULT : known;
  const client = search.get("client") ?? "";
  const compare = search.get("compare") !== "0";

  const today = cairoToday();
  const span: ReportParams = period === "today" ? { period: "custom", from: today, to: today }
    : period === "custom" ? { period, from, to } : { period: period as PeriodName };
  const params: ReportParams = client ? { ...span, client } : span;

  function write(changes: Record<string, string | null>) {
    setSearch((current) => {
      const next = new URLSearchParams(current);
      for (const [key, value] of Object.entries(changes)) if (value) next.set(key, value); else next.delete(key);
      return next;
    }, { replace: true });
  }

  const kept = new URLSearchParams();
  for (const key of ["period", "from", "to", "client", "compare"]) {
    const value = search.get(key);
    if (value) kept.set(key, value);
  }
  const query = kept.toString();
  return {
    period, custom: { from: period === "custom" ? from : "", to: period === "custom" ? to : "" }, client, compare, params, query: query && `?${query}`,
    setPeriod: (name: string) => write({ period: name === DEFAULT ? null : name, from: null, to: null }),
    setCustom: (start: string, end: string) => write({ period: "custom", from: start, to: end }),
    setClient: (id: string) => write({ client: id || null }),
    setCompare: (on: boolean) => write({ compare: on ? null : "0" }),
  };
}
export type ReportFilters = ReturnType<typeof useReportFilters>;
