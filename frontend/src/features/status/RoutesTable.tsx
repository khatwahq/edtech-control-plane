import { ArrowDown, ArrowUp, ArrowUpDown, Gauge } from "lucide-react";
import { useState } from "react";

import { NumberedPagination } from "@/components/crm/NumberedPagination";
import { Button } from "@/components/ui/button";
import { QueryError } from "@/components/ui/query-error";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { cn } from "@/lib/utils";

import { millis, trim } from "./format";
import { Section } from "./parts";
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

  return (
    <Section id="routes-heading" icon={Gauge} title="Slowest routes"
      subtitle={`Sorted by ${HEADINGS.find(([key]) => key === sort)?.[1]} · ${window === "hour" ? "last hour" : "last day"} · route templates only, never a path with ids or data`}
      action={
        <div role="group" aria-label="Routes period" className="inline-flex rounded-md border border-ui-line bg-ui-sunken p-0.5">
          {(["hour", "day"] as const).map((value) => (
            <Button key={value} type="button" variant="ghost" size="sm" aria-pressed={window === value}
              onClick={() => { setWindow(value); setPage(1); }}
              className={cn("h-8 px-3 text-sm font-normal text-ui-ink-soft", window === value && "bg-ui-card font-medium text-ui-ink shadow-sm hover:bg-ui-card")}>
              {value === "hour" ? "Last hour" : "Last day"}
            </Button>
          ))}
        </div>
      }>
      {routes.isError ? (
        <div className="p-4"><QueryError title="Could not load the slowest routes" error={routes.error} retry={routes.refetch} /></div>
      ) : !data ? (
        <div role="status" aria-label="Loading routes" className="space-y-2 p-5">
          {Array.from({ length: 4 }, (_, index) => <Skeleton key={index} className="h-9 w-full" />)}
        </div>
      ) : (
        <>
          <div className="overflow-x-auto">
            <Table aria-label="Slowest routes">
              <TableHeader className="bg-ui-sunken">
                <TableRow>
                  {HEADINGS.map(([column, heading]) => (
                    <TableHead key={column} scope="col" aria-sort={sort === column ? (order === "asc" ? "ascending" : "descending") : undefined}
                      className={column === "route" ? "" : "text-right"}>
                      <Button type="button" variant="ghost" size="sm" onClick={() => sortBy(column)} aria-label={`Sort by ${heading}`}
                        className="h-8 px-2 font-semibold text-ui-ink-muted">
                        {heading}
                        {sort === column ? (order === "asc" ? <ArrowUp className="ml-1 h-3.5 w-3.5" /> : <ArrowDown className="ml-1 h-3.5 w-3.5" />)
                          : <ArrowUpDown className="ml-1 h-3.5 w-3.5 text-ui-ink-muted" />}
                      </Button>
                    </TableHead>
                  ))}
                </TableRow>
              </TableHeader>
              <TableBody>
                {data.results.length ? data.results.map((route) => (
                  <TableRow key={route.route}>
                    <TableCell className="font-mono text-xs text-ui-ink" dir="ltr">{route.route}</TableCell>
                    <TableCell className="text-right tabular-nums">{trim(route.requests, 0)}</TableCell>
                    <TableCell className="text-right tabular-nums font-medium">{millis(route.p95_ms)}</TableCell>
                    <TableCell className="text-right tabular-nums">{millis(route.mean_ms)}</TableCell>
                    <TableCell className="text-right tabular-nums">{millis(route.max_ms)}</TableCell>
                    <TableCell className="text-right tabular-nums">{route.http_4xx}</TableCell>
                    <TableCell className={cn("text-right tabular-nums", route.http_5xx > 0 && "font-semibold text-ui-bad")}>{route.http_5xx}</TableCell>
                  </TableRow>
                )) : (
                  <TableRow><TableCell colSpan={HEADINGS.length} className="h-20 text-center text-ui-ink-muted">
                    No route statistics in this period.
                  </TableCell></TableRow>
                )}
              </TableBody>
            </Table>
          </div>
          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-ui-line px-5 py-3">
            <p className="text-sm text-ui-ink-muted">
              {data.count ? `${(data.page - 1) * data.page_size + 1}–${Math.min(data.page * data.page_size, data.count)} of ${data.count} routes` : "0 routes"}
            </p>
            <NumberedPagination page={data.page} totalPages={data.pages} setPage={setPage}
              hasPrevious={data.page > 1} hasNext={data.page < data.pages} busy={routes.isFetching} />
          </div>
        </>
      )}
    </Section>
  );
}
