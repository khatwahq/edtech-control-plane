import { useT } from "@/i18n";
import { useGrabScroll } from "@/lib/useGrabScroll";
import { edgeAttributes, useScrollEdges } from "@/lib/useScrollEdges";
import { cn } from "@/lib/utils";
import { useBoardText, useFilledBoardText } from "@/pages/designV2/useBoardText";
import {
  closestCenter, DndContext, type DragEndEvent, KeyboardSensor, PointerSensor, useSensor, useSensors,
} from "@dnd-kit/core";
import {
  arrayMove, horizontalListSortingStrategy, SortableContext, sortableKeyboardCoordinates, useSortable,
} from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import {
  type ColumnDef, type ColumnOrderState, flexRender, getCoreRowModel, getSortedRowModel, type Header,
  type RowSelectionState, type SortingState, useReactTable, type VisibilityState,
} from "@tanstack/react-table";
import { ArrowDown, ArrowUp, ArrowUpDown, ChevronUp, GripVertical } from "lucide-react";
import { type ReactNode, useCallback, useState } from "react";

import { Skeleton } from "../ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "../ui/table";
import { countedAr } from "./countedNoun";
import { NumberedPagination } from "./NumberedPagination";
import { spokenColumnDrag } from "./spokenDrag";
import { STICKY_END, STICKY_HEAD } from "./stickyColumn";

import { Button } from "../ui/button";
import { Checkbox } from "../ui/checkbox";
import {
  DropdownMenu, DropdownMenuCheckboxItem, DropdownMenuContent, DropdownMenuTrigger,
} from "../ui/dropdown-menu";

/** The CRM's row checkbox (a native input styled by its forms plugin), checked in the Khatwa primary. */
const ROW_CHECKBOX = "h-4 w-4 rounded border border-gray-300 bg-white shadow-none text-white data-[state=checked]:border-primary data-[state=checked]:bg-primary-strong data-[state=indeterminate]:border-primary data-[state=indeterminate]:bg-primary-strong focus-visible:ring-2 focus-visible:ring-primary focus-visible:ring-offset-2";

export type { ColumnDef } from "@tanstack/react-table";

/**
 * Column metadata: the name shown in the Columns menu and said on the sort and move controls (in English: the table says
 * it in the page's words), whether the column can be hidden, classes for the column's body cells (e.g. `tabular-nums`; never an alignment: headings and values both start at the column's start edge), and `hiddenBelow`: a viewport
 * width (px) under which a hideable column starts hidden, so the columns after it fit; the Columns menu shows it again.
 */
declare module "@tanstack/react-table" {
  // eslint-disable-next-line @typescript-eslint/no-unused-vars
  interface ColumnMeta<TData, TValue> {
    label: string;
    hideable?: boolean;
    className?: string;
    hiddenBelow?: number;
    /** Fixed at the end edge, opaque, with an edge shadow (the leads list's Actions column); it is not dragged. */
    stickyEnd?: boolean;
  }
}

/** The sort button the CRM puts in a sortable column's header. */
function HeaderContent<T>({ header }: { header: Header<T, unknown> }) {
  const tx = useBoardText();
  const sorted = header.column.getIsSorted();
  const name = header.column.columnDef.meta?.label ?? header.id;
  if (header.isPlaceholder) return null;
  return header.column.getCanSort() ? (
    <Button type="button" variant="ghost" onClick={header.column.getToggleSortingHandler()}
      // at the column's start edge, where its values are
      className="w-full justify-start px-0 text-[12px] font-medium text-t3 ar:text-[12.5px]" aria-label={tx("Sort by {name}").replace("{name}", tx(name))}>
      {flexRender(header.column.columnDef.header, header.getContext())}
      {sorted === "asc" ? <ArrowUp className="ml-2 h-4 w-4" />
        : sorted === "desc" ? <ArrowDown className="ml-2 h-4 w-4" />
        : <ArrowUpDown className="ml-2 h-4 w-4" />}
    </Button>
  ) : flexRender(header.column.columnDef.header, header.getContext());
}

/**
 * The columns hidden when the table first shows: those whose `hiddenBelow` is wider than the window then. Decided once:
 * afterwards the person's choices in the Columns menu stand (kept in this page's state only, never in the browser).
 */
function initialVisibility<T>(columns: ColumnDef<T, unknown>[]): VisibilityState {
  const hidden: VisibilityState = {};
  for (const column of columns) {
    const below = column.meta?.hideable ? column.meta.hiddenBelow : undefined;
    if (column.id && below && window.matchMedia?.(`(max-width: ${below - 1}px)`).matches) hidden[column.id] = false;
  }
  return hidden;
}

function ariaSort(header: Header<unknown, unknown>) {
  const sorted = header.column.getIsSorted();
  return sorted === "asc" ? "ascending" : sorted === "desc" ? "descending" : undefined;
}

/**
 * The CRM's SortableHeader (components/leads/LeadsTable.tsx): a grip that appears on hover and drags the column to a
 * new place. The order lives only in this page's state: the CRM persists it in the browser, which the panel never does.
 * The grip also moves with the keyboard (Space, the arrow keys, Space), which the CRM's pointer-only grip does not.
 */
function SortableHeader<T>({ header, dragging }: { header: Header<T, unknown>; dragging: boolean }) {
  const tx = useBoardText();
  const { attributes, listeners, setNodeRef, transform, transition } = useSortable({ id: header.column.id });
  const name = header.column.columnDef.meta?.label ?? header.id;
  return (
    <TableHead ref={setNodeRef} scope="col" aria-sort={ariaSort(header as Header<unknown, unknown>)}
      // Only the drag position is a style, set through the CSSOM as the CSP allows; the rest are the CRM's values as classes.
      style={{ transform: CSS.Transform.toString(transform), transition }}
      className={`group relative cursor-grab touch-none ${dragging ? "bg-gray-300/50 z-10 ring-2 ring-primary shadow-lg" : "bg-transparent z-[1]"}`}>
      <div className="flex items-center gap-2">
        <div {...attributes} {...listeners} aria-label={tx("Move the {name} column").replace("{name}", tx(name))}
          // in the cell's own start padding, so it pushes the heading nowhere
          className="absolute start-0 top-1/2 -translate-y-1/2 opacity-0 group-hover:opacity-100 focus-visible:opacity-100 transition-opacity cursor-grab active:cursor-grabbing p-0.5 rounded hover:bg-gray-100">
          <GripVertical className="h-4 w-4 text-gray-400" aria-hidden="true" />
        </div>
        <HeaderContent header={header} />
      </div>
    </TableHead>
  );
}

export function CrmDataTable<T>({
  label, data, columns, getRowId, selectable = false, rowLabel, error, loading, fetching, selection, onSelectionChange,
  page, count, onPage, hasNext, hasPrevious, noun, stickyFooter = true, sorting: serverSorting, onSortingChange,
  canSelect,
}: {
  label: string;
  data: T[];
  columns: ColumnDef<T, unknown>[];
  getRowId: (row: T) => string;
  /** Adds a checkbox column; the caller shows what can be done with the selected rows. */
  selectable?: boolean;
  /** Whether a row may be selected (default: every row); a row that may not shows a disabled checkbox. */
  canSelect?: (row: T) => boolean;
  /** Each row's name, for its checkbox's accessible name ("Select Client A"). */
  rowLabel?: (row: T) => string;
  loading: boolean;
  fetching: boolean;
  error?: ReactNode;
  count?: number;
  noun: string;
  page: number;
  hasPrevious: boolean;
  hasNext: boolean;
  onPage: (next: number) => void;
  selection?: RowSelectionState;
  onSelectionChange?: (selection: RowSelectionState) => void;
  /**
   * On a full page the footer (count, Columns, pager) sticks to the bottom of the window. Inside a scrolling side
   * sheet it would float over the rows, so a table there passes false and the footer sits below its rows.
   */
  stickyFooter?: boolean;
  /**
   * Server-side sorting (the CRM's leads table sends `ordering` to its API): the sort lives with the caller (in the
   * URL), the rows arrive sorted, and a header click asks the caller for the next sort. Left out, the table sorts the
   * rows on screen itself.
   */
  sorting?: SortingState;
  onSortingChange?: (sorting: SortingState) => void;
}) {
  const { language } = useT();
  const tx = useBoardText();
  const fill = useFilledBoardText();
  const [ownSorting, setSorting] = useState<SortingState>([]);
  const sorting = serverSorting ?? ownSorting;
  const [visibility, setVisibility] = useState<VisibilityState>(() => initialVisibility(columns));
  const [ownSelection, setOwnSelection] = useState<RowSelectionState>({});
  const [columnOrder, setColumnOrder] = useState<ColumnOrderState>([]);
  const [dragging, setDragging] = useState<string | null>(null);
  const sensors = useSensors(
    useSensor(PointerSensor, { activationConstraint: { distance: 8 } }),
    useSensor(KeyboardSensor, { coordinateGetter: sortableKeyboardCoordinates }),
  );
  const rowSelection = selection ?? ownSelection;

  const select: ColumnDef<T, unknown> = {
    id: "select",
    enableSorting: false,
    meta: { label: "Select" },
    header: ({ table }) => (
      <Checkbox aria-label={tx("Select all rows on this page")} className={ROW_CHECKBOX}
        checked={table.getIsAllRowsSelected() ? true : table.getIsSomeRowsSelected() ? "indeterminate" : false}
        onCheckedChange={(checked) => table.toggleAllRowsSelected(checked === true)} />
    ),
    cell: ({ row }) => (
      <Checkbox className={ROW_CHECKBOX} aria-label={tx("Select {name}").replace("{name}", rowLabel ? rowLabel(row.original) : row.id)} checked={row.getIsSelected()}
        disabled={!row.getCanSelect()} onCheckedChange={(checked) => row.toggleSelected(checked === true)} />
    ),
  };

  const table = useReactTable({
    data,
    columns: selectable ? [select, ...columns] : columns,
    getRowId,
    state: { sorting, columnVisibility: visibility, rowSelection, columnOrder },
    onColumnOrderChange: setColumnOrder,
    enableRowSelection: selectable && canSelect ? (row) => canSelect(row.original) : selectable,
    manualSorting: serverSorting !== undefined,
    enableMultiSort: serverSorting === undefined,
    onSortingChange: (updater) => {
      const next = typeof updater === "function" ? updater(sorting) : updater;
      if (onSortingChange) onSortingChange(next);
      else setSorting(next);
    },
    onColumnVisibilityChange: setVisibility,
    onRowSelectionChange: (updater) => {
      const next = typeof updater === "function" ? updater(rowSelection) : updater;
      if (onSelectionChange) onSelectionChange(next);
      else setOwnSelection(next);
    },
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
  });

  const hideable = table.getAllColumns().filter((column) => column.columnDef.meta?.hideable);
  const pageSize = 50;
  const busy = loading || fetching;
  const grabScroll = useGrabScroll<HTMLDivElement>();
  // A table wider than its card scrolls sideways inside it, never cut: an always-drawn scrollbar, and a fade on the
  // side that hides columns.
  const [followEdges, edges] = useScrollEdges<HTMLDivElement>();
  const scroller = useCallback((element: HTMLDivElement | null) => {
    grabScroll(element);
    followEdges(element);
  }, [grabScroll, followEdges]);
  // As in the CRM's leads table: with a selection column, the first data column stays in view beside it.
  const leaves = table.getVisibleLeafColumns();
  const stickyColumn = leaves[0]?.id === "select" ? leaves[1]?.id : undefined;
  // As in the CRM: the selection column and the sticky column stay put; every other column can be dragged.
  const movable = leaves.filter((column) => column.id !== "select" && column.id !== stickyColumn && !column.columnDef.meta?.stickyEnd)
    .map((column) => column.id);

  function onDragEnd({ active, over }: DragEndEvent) {
    setDragging(null);
    if (!over || active.id === over.id) return;
    const order = table.getAllLeafColumns().map((column) => column.id);
    const from = order.indexOf(String(active.id));
    const to = order.indexOf(String(over.id));
    if (from >= 0 && to >= 0) setColumnOrder(arrayMove(order, from, to));
  }

  return (
    <div className="relative h-full flex flex-col">
      <div className="rounded-[8px] border bg-white flex-1 flex flex-col relative min-w-0">
        {error ? <div className="p-4">{error}</div> : loading ? (
          <div role="status" aria-label={tx("Loading {name}").replace("{name}", tx(noun))} className="space-y-4">
            <Skeleton className="h-12 w-full bg-gray-100" />
            <div className="px-4 pb-2 space-y-2">
              {Array.from({ length: 5 }, (_, index) => <Skeleton key={index} className="h-12 w-full" />)}
            </div>
          </div>
        ) : (
          <div className="scroll-x-frame flex-1 flex flex-col min-h-0" {...edgeAttributes(edges)}>
            <div ref={scroller} className="scroll-x-visible flex-1 overflow-auto max-h-[70vh]">
              <Table aria-label={label} className="relative" overflow={false}>
                <TableHeader className="sticky top-0 bg-surface z-20 border-b border-line">
                  <DndContext accessibility={{ container: document.body, ...spokenColumnDrag(fill, (id) => tx(table.getColumn(id)?.columnDef.meta?.label ?? id), leaves.map((column) => column.id)) }} sensors={sensors} collisionDetection={closestCenter}
                    onDragStart={({ active }) => setDragging(String(active.id))} onDragEnd={onDragEnd} onDragCancel={() => setDragging(null)}>
                    <SortableContext items={movable} strategy={horizontalListSortingStrategy}>
                      {table.getHeaderGroups().map((group) => (
                        <TableRow key={group.id}>
                          {group.headers.map((header) => header.column.id === "select" || header.column.id === stickyColumn
                            || header.column.columnDef.meta?.stickyEnd ? (
                            <TableHead key={header.id} scope="col" aria-sort={ariaSort(header as Header<unknown, unknown>)}
                              className={header.column.columnDef.meta?.stickyEnd ? cn(STICKY_END, STICKY_HEAD)
                                : header.column.id === "select" ? "sticky left-0 z-20 bg-surface shadow-sticky"
                                : "sticky left-[41px] z-10 bg-surface shadow-sticky"}>
                              <HeaderContent header={header} />
                            </TableHead>
                          ) : <SortableHeader key={header.id} header={header} dragging={dragging === header.column.id} />)}
                        </TableRow>
                      ))}
                    </SortableContext>
                  </DndContext>
                </TableHeader>
                <TableBody>
                  {table.getRowModel().rows.length ? table.getRowModel().rows.map((row) => (
                    <TableRow key={row.id} data-state={row.getIsSelected() ? "selected" : undefined}>
                      {row.getVisibleCells().map((cell) => (
                        <TableCell key={cell.id} className={cn(cell.column.columnDef.meta?.stickyEnd ? STICKY_END
                          : cell.column.id === "select"
                          ? "sticky left-0 z-10 bg-white shadow-sticky"
                          : cell.column.id === stickyColumn ? "sticky left-[41px] z-10 bg-white shadow-sticky" : undefined,
                        cell.column.columnDef.meta?.className)}>
                          {flexRender(cell.column.columnDef.cell, cell.getContext())}
                        </TableCell>
                      ))}
                    </TableRow>
                  )) : (
                    <TableRow><TableCell colSpan={table.getVisibleLeafColumns().length} className="h-24 text-center bg-white">
                      {tx("No results.")}
                    </TableCell></TableRow>
                  )}
                </TableBody>
              </Table>
              {fetching && <div className="absolute inset-0 bg-white/30 backdrop-blur-sm z-20" />}
            </div>
          </div>
        )}
      </div>
      <div className={cn("bg-white py-4 border-t px-5 rounded-b-[8px]", stickyFooter && "sticky bottom-1 z-20")}>
        <div className="flex items-center justify-between flex-wrap gap-2">
          <div className="flex items-center space-x-2">
            {busy ? <Skeleton className="h-8 w-40 bg-gray-100" /> : count !== undefined &&
              <div className="text-sm text-gray-500">
                {tx("Showing {from} to {to} of {count} {noun}").replace("{from}", String(data.length ? (page - 1) * pageSize + 1 : 0))
                  .replace("{to}", String(data.length ? Math.min(page * pageSize, count) : 0)).replace("{count} {noun}", (language === "ar" && countedAr(noun, count)) || `${count} ${tx(noun)}`)}
              </div>}
            {hideable.length > 0 && <DropdownMenu>
              <DropdownMenuTrigger asChild>
                <Button variant="outline" className="flex items-center justify-between space-x-2 shadow-none bg-transparent" size="sm">
                  <span>{tx("Columns")}</span><ChevronUp className="w-5 h-5" />
                </Button>
              </DropdownMenuTrigger>
              <DropdownMenuContent align="end">
                {hideable.map((column) => (
                  <DropdownMenuCheckboxItem key={column.id} className="capitalize" checked={column.getIsVisible()}
                    onSelect={(event) => event.preventDefault()} onCheckedChange={(value) => column.toggleVisibility(!!value)}>
                    {tx(column.columnDef.meta?.label ?? column.id)}
                  </DropdownMenuCheckboxItem>
                ))}
              </DropdownMenuContent>
            </DropdownMenu>}
          </div>
          <NumberedPagination page={page} totalPages={Math.ceil((count ?? 0) / pageSize)} setPage={onPage}
            hasPrevious={hasPrevious} hasNext={hasNext} busy={busy} />
        </div>
      </div>
    </div>
  );
}
