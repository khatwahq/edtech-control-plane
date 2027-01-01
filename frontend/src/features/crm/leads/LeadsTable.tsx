import { type PointerEvent, type ReactNode, useRef } from "react";
import { useNavigate } from "react-router";

import { Num } from "@/components/ds/Num";
import { useListKeys, isTypingTarget } from "@/components/ds/useListKeys";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Skeleton } from "@/components/ui/skeleton";
import { useNarrow } from "@/lib/useNarrow";
import { cn } from "@/lib/utils";
import { useBoardText, useFilledBoardText } from "@/pages/designV2/useBoardText";

import type { ContactField, Prospect, Source, Stage } from "../crmApi";
import { LeadAction, LeadCreated, LeadName, LeadNext, LeadOwner, LeadPhone, LeadPriority, LeadSaid, LeadStage, SortMark } from "./LeadCells";
import { leadPath } from "./leadLook";
import { CHECK_WIDTH, LEAD_COLUMNS, LOG_WIDTH, NAME_WIDTH, type LeadColumn, nextSort } from "./leadColumns";
import type { ShownContact } from "./useShownContacts";
import { useLeadKeys } from "./useLeadKeys";

export interface LeadsTableProps {
  rows: Prospect[] | undefined;
  columns: LeadColumn[];
  stages: Stage[] | undefined;
  sources: Source[] | undefined;
  sort: string;
  onSort: (sort: string) => void;
  dim: boolean;
  shown: Record<string, ShownContact>;
  /** Whether this person works this lead: shows its number, logs an action. */
  works: (prospect: Prospect) => boolean;
  onShow: (prospect: Prospect, field: ContactField) => void;
  onLog: (prospect: Prospect) => void;
  /** Null: this person changes nothing in bulk, so there are no boxes. */
  chosen: Set<string> | null;
  selectable: (prospect: Prospect) => boolean;
  onChoose: (ids: string[], on: boolean) => void;
  footer: ReactNode;
}

/** One line of typed text, cut at its own end: it stays at the column's start edge, and a Latin name in Arabic keeps its beginning. */
const Cut = ({ text }: { text: string | null | undefined }) => <span className="flex text-[12px] text-t2">{text ? <span dir="auto" className="min-w-0 truncate">{text}</span> : "—"}</span>;

/** The table moves under the mouse, as the board draws it; the wheel, a finger and the keyboard scroll it as usual. */
function useDragScroll() {
  const drag = useRef<{ x: number; left: number } | null>(null);
  return {
    onPointerDown: (event: PointerEvent<HTMLDivElement>) => {
      if (event.pointerType !== "mouse" || event.button !== 0 || (event.target as Element).closest("a, button, input, [role=checkbox], .select-all")) return;
      drag.current = { x: event.clientX, left: event.currentTarget.scrollLeft };
    },
    onPointerMove: (event: PointerEvent<HTMLDivElement>) => { if (drag.current) event.currentTarget.scrollLeft = drag.current.left - (event.clientX - drag.current.x); },
    onPointerUp: () => { drag.current = null; },
    onPointerLeave: () => { drag.current = null; },
  };
}

export function LeadsTable(props: LeadsTableProps) {
  const { rows, columns, stages, sources, sort, onSort, dim, shown, works, onShow, onLog, chosen, selectable, onChoose, footer } = props;
  const tx = useBoardText();
  const fill = useFilledBoardText();
  const navigate = useNavigate();
  const narrow = useNarrow();
  const drag = useDragScroll();
  const list = rows ?? [];
  const { active, rowProps } = useListKeys({ count: list.length, onOpen: (index) => { const row = list[index]; if (row) navigate(leadPath(row)); } });
  useLeadKeys(isTypingTarget, (key) => {
    const row = list[active];
    if (!row || !works(row)) return false;
    if (key === "l") onLog(row);
    else if (row.has_whatsapp) onShow(row, "whatsapp");
    return true;
  });
  const free = chosen ? list.filter(selectable) : [];
  const picked = free.filter((row) => chosen!.has(row.id)).length;
  const cells = LEAD_COLUMNS.filter((column) => columns.includes(column.id));
  const log = (row: Prospect) => works(row) && <Button type="button" variant="secondary" size="compact" aria-label={fill("Log an action on {name}", { name: row.name })} onClick={() => onLog(row)}>{tx("Log action")}</Button>;
  const box = (row: Prospect) => <Checkbox checked={chosen!.has(row.id)} disabled={!selectable(row)} aria-label={fill("Select {name}", { name: row.name })} onCheckedChange={(on) => onChoose([row.id], on === true)} />;
  const cell = (id: LeadColumn, row: Prospect): ReactNode => {
    switch (id) {
      case "phone": return <LeadPhone prospect={row} shown={shown[row.id]} canShow={works(row)} onShow={(field) => onShow(row, field)} />;
      case "stage": return <LeadStage prospect={row} stages={stages} />;
      case "next": return <LeadNext prospect={row} />;
      case "action": return <LeadAction prospect={row} />;
      case "said": return <LeadSaid prospect={row} />;
      case "priority": return <LeadPriority prospect={row} />;
      case "owner": return <LeadOwner prospect={row} />;
      case "source": { const source = sources?.find((one) => one.slug === row.source); return <Cut text={row.source && tx(source?.name ?? row.source)} />; }
      case "subject": return <Cut text={row.subject} />;
      case "created": return <LeadCreated prospect={row} />;
    }
  };

  if (narrow) {
    return (
      <div className="overflow-hidden rounded-xl border border-line-panel">
        <ul aria-label={tx("Leads")} aria-busy={!rows} className={cn("m-0 list-none p-0", dim && "opacity-60")}>
          {!rows && [1, 2, 3].map((key) => <li key={key} className="border-b border-line p-3.5"><Skeleton aria-hidden className="h-24 rounded-lg" /></li>)}
          {list.map((row) => (
            <li key={row.id} className={cn("flex flex-col gap-2.5 border-b border-line p-3.5", chosen?.has(row.id) && "bg-blue-tint")}>
              <div className="flex items-start gap-2.5">{chosen && <span className="pt-0.5">{box(row)}</span>}<div className="min-w-0 flex-1"><LeadName prospect={row} /></div><LeadStage prospect={row} stages={stages} /></div>
              <div className="grid grid-cols-2 gap-2.5"><LeadNext prospect={row} /><LeadAction prospect={row} /></div>
              <LeadSaid prospect={row} />
              <div className="flex items-center justify-between gap-2"><LeadPhone prospect={row} shown={shown[row.id]} canShow={works(row)} onShow={(field) => onShow(row, field)} />{log(row)}</div>
            </li>
          ))}
        </ul>
        {footer}
      </div>
    );
  }

  const width = (chosen ? CHECK_WIDTH : 0) + NAME_WIDTH + LOG_WIDTH + cells.reduce((sum, column) => sum + column.width, 0);
  const HEAD = "h-[38px] border-b border-line-panel bg-soft px-2.5 text-start text-[11.5px] font-semibold text-t3";
  const nameAt = chosen ? "start-10" : "start-0";
  const heading = (name: string, sortName?: string) => {
    if (!sortName) return tx(name);
    const on = sort === sortName ? "ascending" : sort === `-${sortName}` ? "descending" : "none";
    return <Button type="button" variant="bare" size="bare" className="group h-6 gap-1 border-0 px-0 text-[11.5px] font-semibold text-t3" onClick={() => onSort(nextSort(sort, sortName))}>{tx(name)}<SortMark on={on} /></Button>;
  };
  const sorted = (name?: string) => (name && sort.replace("-", "") === name ? (sort.startsWith("-") ? "descending" : "ascending") : undefined);
  return (
    <div className="overflow-hidden rounded-xl border border-line-panel">
      <div {...drag} tabIndex={0} role="group" aria-label={tx("Leads table, scrolls sideways")} className="relative isolate cursor-grab overflow-x-auto [scrollbar-color:var(--color-line-panel)_transparent] [scrollbar-width:thin] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring active:cursor-grabbing">
        <table aria-label={tx("Leads")} aria-busy={!rows} style={{ width, minWidth: "100%" }} className="table-fixed border-separate border-spacing-0">
          <colgroup>{chosen && <col style={{ width: CHECK_WIDTH }} />}<col style={{ width: NAME_WIDTH }} />{cells.map((column) => <col key={column.id} style={{ width: column.width }} />)}<col style={{ width: LOG_WIDTH }} /></colgroup>
          <thead>
            <tr>
              {chosen && <th scope="col" className={cn(HEAD, "sticky start-0 z-[2] px-3")}><Checkbox checked={picked > 0 && picked === free.length ? true : picked ? "indeterminate" : false} disabled={!free.length} aria-label={tx("Select every lead on this page")} onCheckedChange={(on) => onChoose(free.map((row) => row.id), on === true)} /></th>}
              <th scope="col" aria-sort={sorted("name")} className={cn(HEAD, "sticky z-[2] border-e", nameAt)}>{heading("Lead · section", "name")}</th>
              {cells.map((column) => <th key={column.id} scope="col" aria-sort={sorted(column.sort)} className={HEAD}>{heading(column.head, column.sort)}</th>)}
              <th scope="col" className={cn(HEAD, "sticky end-0 z-[2] border-s")}><span className="sr-only">{tx("Log action")}</span></th>
            </tr>
          </thead>
          <tbody className={cn(dim && "opacity-60")}>
            {!rows && [1, 2, 3, 4, 5].map((key) => <tr key={key}><td colSpan={cells.length + (chosen ? 3 : 2)} className="h-[60px] border-b border-line px-3"><Skeleton aria-hidden className="h-8 rounded-md" /></td></tr>)}
            {list.map((row, index) => {
              const { selected, rowRef, onActivate } = rowProps(index);
              const on = chosen?.has(row.id);
              const paint = on ? "bg-surface [background-image:linear-gradient(var(--color-blue-tint),var(--color-blue-tint))]" : selected ? "bg-soft" : "bg-surface";
              const TD = cn("h-[60px] overflow-hidden border-b border-line px-2.5 align-middle", paint);
              return (
                <tr key={row.id} ref={rowRef} aria-selected={chosen ? Boolean(on) : undefined} data-active={selected || undefined} onClick={onActivate}>
                  {chosen && <td className={cn(TD, "sticky start-0 z-[2] px-3")}><span className="flex">{box(row)}</span></td>}
                  <td className={cn(TD, "sticky z-[2] border-e border-e-line-panel", nameAt)}><LeadName prospect={row} /></td>
                  {cells.map((column) => <td key={column.id} className={TD}>{cell(column.id, row)}</td>)}
                  <td className={cn(TD, "sticky end-0 z-[2] border-s border-s-line-panel text-end")}>{log(row)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {footer}
    </div>
  );
}

const KEY = "rounded-[5px] border border-line-panel bg-soft px-1.5 py-0.5 font-mono text-[11px] text-t3";

/** The table's last line: what is chosen and what to do with it, else the page of the list; then how to move. */
export function LeadsFooter({ chosen, actions, count, page, rows, hasPrevious, hasNext, onPage }: {
  chosen: number; actions: ReactNode; count: number | undefined; page: number; rows: number; hasPrevious: boolean; hasNext: boolean; onPage: (page: number) => void;
}) {
  const tx = useBoardText();
  const fill = useFilledBoardText();
  const first = rows ? (page - 1) * 50 + 1 : 0;
  return (
    <div className={cn("flex min-h-[46px] flex-wrap items-center gap-2 px-3 py-1.5", chosen > 0 && "bg-blue-tint")}>
      {chosen > 0
        ? <div role="region" aria-label={tx("Selected leads")} className="flex flex-wrap items-center gap-2"><span className="text-[12.5px] font-semibold text-primary-text"><Num>{chosen}</Num> {tx("selected · control")}</span>{actions}</div>
        : count !== undefined && <span className="text-[12.5px] text-t3">{fill("{first} to {last} of {count}", { first, last: first + Math.max(0, rows - 1), count })}</span>}
      {(hasPrevious || hasNext) && <span className="flex gap-2"><Button type="button" variant="secondary" size="compact" disabled={!hasPrevious} onClick={() => onPage(page - 1)}>{tx("Previous")}</Button><Button type="button" variant="secondary" size="compact" disabled={!hasNext} onClick={() => onPage(page + 1)}>{tx("Next")}</Button></span>}
      <span className="ms-auto text-[12px] text-t3 max-[1100px]:hidden">{tx("Drag the table sideways")}</span>
      <span className="ms-3 flex items-center gap-2 text-[12px] text-t3 max-[1100px]:hidden">
        <kbd className={KEY}>↑↓</kbd>{tx("move · rule")}<kbd className={KEY}>L</kbd>{tx("log action · rule")}<kbd className={KEY}>W</kbd>{tx("WhatsApp")}
      </span>
    </div>
  );
}
