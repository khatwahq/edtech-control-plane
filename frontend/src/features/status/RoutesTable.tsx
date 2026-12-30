import { ArrowDown, ArrowUp, ArrowUpDown } from "lucide-react";
import { useState } from "react";

import { Button } from "@/components/ui/button";
import { QueryError } from "@/components/ui/query-error";
import { SegmentedControl } from "@/components/ui/segmented-control";
import { Skeleton } from "@/components/ui/skeleton";
import { useBoardText, useFilledBoardText } from "@/pages/designV2/useBoardText";

import { millis, trim } from "./format";
import { CELL, Figure, HEAD, Section, StatusTable } from "./parts";
import { type RouteColumn, type RoutesPage, useGetServerRoutesQuery } from "./statusApi";

const HEADINGS: [RouteColumn, string][] = [
  ["route", "Route"],
  ["requests", "Requests"],
  ["p95_ms", "p95"],
  ["mean_ms", "Mean"],
  ["max_ms", "Max"],
  ["http_4xx", "4xx"],
  ["http_5xx", "5xx"],
];

/**
 * The slowest routes (route templates only, never a requested path): sorted on any column by the server, 10 a page,
 * over the last hour or the last day.
 */
export function RoutesTable({ serverId, poll }: { serverId: string; poll: number }) {
  const tx = useBoardText();
  const fill = useFilledBoardText();
  const [window, setWindow] = useState<RoutesPage["window"]>("hour");
  const [sort, setSort] = useState<RouteColumn>("p95_ms");
  const [order, setOrder] = useState<"asc" | "desc">("desc");
  const [page, setPage] = useState(1);
  const routes = useGetServerRoutesQuery({ id: serverId, window, sort, order, page }, { pollingInterval: poll });
  const data = routes.data; // the last page stays while the next one loads

  function sortBy(column: RouteColumn) {
    if (column === sort) setOrder(order === "desc" ? "asc" : "desc");
    else {
      setSort(column);
      setOrder(column === "route" ? "asc" : "desc");
    }
    setPage(1);
  }

  const span = tx(window === "hour" ? "last hour" : "last day");
  return (
    <Section id="routes-heading" title={tx("Slowest routes")}
      subtitle={`${fill("Sorted by {column}", { column: tx(HEADINGS.find(([key]) => key === sort)![1]) })} · ${span} · ${tx("route templates only, never a path with ids or data")}`}
      action={
        <SegmentedControl label={tx("Routes period")} value={window} onValueChange={(value) => { setWindow(value as RoutesPage["window"]); setPage(1); }}
          options={[{ value: "hour", label: tx("Last hour") }, { value: "day", label: tx("Last day") }]} />
      }>
      {routes.isError ? (
        <div className="p-4"><QueryError title={tx("Could not load the slowest routes")} error={routes.error} retry={routes.refetch} /></div>
      ) : !data ? (
        <div role="status" aria-label={tx("Loading routes")} className="flex flex-col gap-2 p-5">
          {Array.from({ length: 4 }, (_, index) => <Skeleton key={index} className="h-9 w-full" />)}
        </div>
      ) : (
        <>
          <StatusTable sorts label={tx("Slowest routes")} head={HEADINGS.map(([column, heading]) => (
            <th key={column} role="columnheader" scope="col" aria-sort={sort === column ? (order === "asc" ? "ascending" : "descending") : undefined} className={HEAD}>
              <Button type="button" variant="bare" size="bare" onClick={() => sortBy(column)} aria-label={fill("Sort by {column}", { column: tx(heading) })}
                className="gap-1 text-[12.5px]! hover:text-t1">
                {tx(heading)}
                {sort === column ? (order === "asc" ? <ArrowUp aria-hidden="true" className="size-3.5" /> : <ArrowDown aria-hidden="true" className="size-3.5" />)
                  : <ArrowUpDown aria-hidden="true" className="size-3.5 opacity-50" />}
              </Button>
            </th>
          ))}>
            {data.results.length ? data.results.map((route) => (
              <tr role="row" key={route.route}>
                <td role="cell" data-label={tx("Route")} className={CELL}><Figure className="font-mono text-[12px]">{route.route}</Figure></td>
                <td role="cell" data-label={tx("Requests")} className={CELL}><Figure>{trim(route.requests, 0)}</Figure></td>
                <td role="cell" data-label={tx("p95")} className={CELL}><Figure className="font-medium">{millis(route.p95_ms)}</Figure></td>
                <td role="cell" data-label={tx("Mean")} className={CELL}><Figure>{millis(route.mean_ms)}</Figure></td>
                <td role="cell" data-label={tx("Max")} className={CELL}><Figure>{millis(route.max_ms)}</Figure></td>
                <td role="cell" data-label={tx("4xx")} className={CELL}><Figure>{route.http_4xx}</Figure></td>
                <td role="cell" data-label={tx("5xx")} className={CELL}><Figure className={route.http_5xx > 0 ? "font-semibold text-bad" : undefined}>{route.http_5xx}</Figure></td>
              </tr>
            )) : (
              <tr role="row"><td role="cell" colSpan={HEADINGS.length} className="px-5 py-8 text-center text-t3">{tx("No route statistics in this period.")}</td></tr>
            )}
          </StatusTable>
          {data.count > 0 && (
            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-line px-5 py-3">
              <p className="m-0 text-[13px] text-t3">
                {fill("{range} of {count} routes", { range: `${(data.page - 1) * data.page_size + 1}–${Math.min(data.page * data.page_size, data.count)}`, count: data.count })}
              </p>
              {data.pages > 1 && (
                <nav aria-label={tx("Pages")} className="flex items-center gap-2">
                  <Button type="button" variant="secondary" size="compact" disabled={data.page <= 1 || routes.isFetching} onClick={() => setPage(data.page - 1)}>{tx("Previous")}</Button>
                  <Button type="button" variant="secondary" size="compact" disabled={data.page >= data.pages || routes.isFetching} onClick={() => setPage(data.page + 1)}>{tx("Next")}</Button>
                </nav>
              )}
            </div>
          )}
        </>
      )}
    </Section>
  );
}
