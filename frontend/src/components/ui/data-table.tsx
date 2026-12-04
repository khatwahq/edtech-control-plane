/**
 * DataTable (adapted from the reference CRM's DataTable.tsx and its leads table): TanStack Table (headless, renders no
 * styles) with sorting, column visibility and row selection. Pagination is the server's (the caller renders Pager);
 * sorting orders the rows on screen, the page the server sent (the API has no ordering parameter yet: docs/PHASES.md).
 * Column visibility and selection live in memory only: never browser storage.
 */
import {
  type ColumnDef, flexRender, getCoreRowModel, getSortedRowModel, type RowSelectionState, type SortingState,
  useReactTable, type VisibilityState,
} from "@tanstack/react-table";
import { ArrowDown, ArrowUp, ArrowUpDown, Columns3 } from "lucide-react";
import { type ReactNode, useState } from "react";

import { cn } from "@/lib/utils";

import { Button } from "./button";
import { Checkbox } from "./checkbox";
import {
  DropdownMenu, DropdownMenuCheckboxItem, DropdownMenuContent, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger,
} from "./dropdown-menu";

export type { ColumnDef } from "@tanstack/react-table";

/** Column metadata: the name shown in the Columns menu, whether the column can be hidden, cell classes. */
declare module "@tanstack/react-table" {
  // eslint-disable-next-line @typescript-eslint/no-unused-vars
  interface ColumnMeta<TData, TValue> {
    label: string;
    hideable?: boolean;
    className?: string;
  }
}

/** The Columns menu: show or hide each hideable column. */
function ColumnsMenu<T>({ table }: { table: ReturnType<typeof useReactTable<T>> }) {
  const columns = table.getAllLeafColumns().filter((column) => column.columnDef.meta?.hideable);
  if (!columns.length) return null;
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="secondary"><Columns3 aria-hidden="true" className="h-4 w-4" />Columns</Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent>
        <DropdownMenuLabel>Shown columns</DropdownMenuLabel>
        <DropdownMenuSeparator />
        {columns.map((column) => (
          <DropdownMenuCheckboxItem key={column.id} checked={column.getIsVisible()}
            onCheckedChange={(checked) => column.toggleVisibility(checked === true)} onSelect={(event) => event.preventDefault()}>
            {column.columnDef.meta?.label ?? column.id}
          </DropdownMenuCheckboxItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

export function DataTable<T>({
  label, data, columns, getRowId, selectable = false, rowLabel, toolbar, empty, selection, onSelectionChange,
}: {
  label: string;
  data: T[];
  columns: ColumnDef<T, unknown>[];
  getRowId: (row: T) => string;
  /** Adds a checkbox column; the caller shows what can be done with the selected rows. */
  selectable?: boolean;
  /** Each row's name, for its checkbox's accessible name ("Select Client A"). */
  rowLabel?: (row: T) => string;
  /** Rendered before the Columns button (search, filter, actions). */
  toolbar?: ReactNode;
  /** Shown instead of the table when there is no row. */
  empty?: ReactNode;
  selection?: RowSelectionState;
  onSelectionChange?: (selection: RowSelectionState) => void;
}) {
  const [sorting, setSorting] = useState<SortingState>([]);
  const [visibility, setVisibility] = useState<VisibilityState>({});
  const [ownSelection, setOwnSelection] = useState<RowSelectionState>({});
  const rowSelection = selection ?? ownSelection;

  const select: ColumnDef<T, unknown> = {
    id: "select",
    enableSorting: false,
    meta: { label: "Select", className: "w-10" },
    header: ({ table }) => (
      <Checkbox aria-label="Select all rows on this page"
        checked={table.getIsAllRowsSelected() ? true : table.getIsSomeRowsSelected() ? "indeterminate" : false}
        onCheckedChange={(checked) => table.toggleAllRowsSelected(checked === true)} />
    ),
    cell: ({ row }) => (
      <Checkbox aria-label={`Select ${rowLabel ? rowLabel(row.original) : row.id}`} checked={row.getIsSelected()}
        onCheckedChange={(checked) => row.toggleSelected(checked === true)} />
    ),
  };

  const table = useReactTable({
    data,
    columns: selectable ? [select, ...columns] : columns,
    getRowId,
    state: { sorting, columnVisibility: visibility, rowSelection },
    enableRowSelection: selectable,
    onSortingChange: setSorting,
    onColumnVisibilityChange: setVisibility,
    onRowSelectionChange: (updater) => {
      const next = typeof updater === "function" ? updater(rowSelection) : updater;
      if (onSelectionChange) onSelectionChange(next);
      else setOwnSelection(next);
    },
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
  });

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <div className="flex min-w-0 flex-1 flex-wrap items-center gap-2">{toolbar}</div>
        <ColumnsMenu table={table} />
      </div>
      {!data.length && empty ? empty : (
        <div className="overflow-x-auto rounded-card border border-border bg-surface shadow-card">
          <table aria-label={label} className="w-full text-start text-label text-ink">
            <thead className="bg-surface-soft text-ink-muted-on-soft">
              {table.getHeaderGroups().map((group) => (
                <tr key={group.id}>
                  {group.headers.map((header) => {
                    const sorted = header.column.getIsSorted();
                    const name = header.column.columnDef.meta?.label ?? header.id;
                    return (
                      <th key={header.id} scope="col"
                        aria-sort={sorted === "asc" ? "ascending" : sorted === "desc" ? "descending" : undefined}
                        className={cn("px-4 py-3 text-start font-medium", header.column.columnDef.meta?.className)}>
                        {header.isPlaceholder ? null : header.column.getCanSort() ? (
                          <button type="button" onClick={header.column.getToggleSortingHandler()}
                            className="inline-flex items-center gap-1 hover:text-ink" aria-label={`Sort by ${name}`}>
                            {flexRender(header.column.columnDef.header, header.getContext())}
                            {sorted === "asc" ? <ArrowUp aria-hidden="true" className="h-3.5 w-3.5" />
                              : sorted === "desc" ? <ArrowDown aria-hidden="true" className="h-3.5 w-3.5" />
                              : <ArrowUpDown aria-hidden="true" className="h-3.5 w-3.5 opacity-50" />}
                          </button>
                        ) : flexRender(header.column.columnDef.header, header.getContext())}
                      </th>
                    );
                  })}
                </tr>
              ))}
            </thead>
            <tbody className="divide-y divide-border">
              {table.getRowModel().rows.map((row) => (
                <tr key={row.id} data-state={row.getIsSelected() ? "selected" : undefined}
                  className="hover:bg-surface-soft/60 data-[state=selected]:bg-surface-soft">
                  {row.getVisibleCells().map((cell) => (
                    <td key={cell.id} className={cn("px-4 py-3", cell.column.columnDef.meta?.className)}>
                      {flexRender(cell.column.columnDef.cell, cell.getContext())}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}

/** The bar at the bottom while rows are selected (the reference CRM's ActionBar, without any export): count, clear, actions. */
export function SelectionBar({ count, onClear, children }: { count: number; onClear: () => void; children: ReactNode }) {
  if (!count) return null;
  return (
    <div role="region" aria-label="Selected rows"
      className="fixed inset-x-0 bottom-6 z-30 mx-auto flex w-fit items-center gap-3 rounded-card border border-border bg-surface px-4 py-2 shadow-overlay">
      <span className="text-label font-medium text-ink">{count} selected</span>
      <Button variant="ghost" size="sm" onClick={onClear}>Clear</Button>
      <span aria-hidden="true" className="h-5 w-px bg-border" />
      {children}
    </div>
  );
}
