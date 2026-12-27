import { ArrowUpDown, MoreHorizontal, Plus, RotateCw, TriangleAlert } from "lucide-react";
import { type ReactNode, useEffect, useRef, useState } from "react";

import { isTypingTarget } from "@/components/ds/useListKeys";
import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { Tooltip, TooltipProvider } from "@/components/ui/tooltip";
import { ExportButton } from "@/features/exports/ExportButton";
import { cn } from "@/lib/utils";

import { Amount, FinanceTabs } from "../expenses/bits";
import { useFinanceText } from "../text";
import { NewInvoiceButton } from "./NewInvoice";
import { RecordPaymentButton } from "./RecordPayment";

/** A button the person's role does not allow: in its place, disabled, saying why. */
export function NotAllowed({ why, children }: { why?: string; children: ReactNode }) {
  const { tx } = useFinanceText();
  return (
    <TooltipProvider delayDuration={150}>
      <Tooltip content={why ?? tx("Not allowed for your role")}><span tabIndex={0} className="inline-flex">{children}</span></Tooltip>
    </TooltipProvider>
  );
}

export function PlusMark() {
  return <Plus aria-hidden="true" strokeWidth={1.75} className="size-3.5" />;
}

/** The Finance page's frame, as Screen 22 draws it: the title with its three buttons, then the tab bar. */
export function FinanceFrame({ current, paused, exportFilters, children }: { current: "contracts" | "payments" | "invoices" | "revenue"; /** Finance could not be loaded: nothing is recorded until it is. */ paused?: boolean; /** The tab's own filters, for its file. */ exportFilters?: Record<string, string | undefined>; children: ReactNode }) {
  const { tx } = useFinanceText();
  return (
    <div className="flex min-w-0 flex-col gap-6 [line-height:normal]">
      <div className="flex flex-wrap items-center gap-3.5">
        <h1 className="m-0 text-[28px] font-semibold leading-[1.3] text-t1 en:tracking-[-0.03em] ar:text-[26px]">{tx("Finance")}</h1>
        <span className="ms-auto flex flex-wrap gap-2">
          <ExportButton dataset={current === "revenue" ? "revenue_share" : current} filters={exportFilters} disabled={paused} />
          <RecordPaymentButton variant="secondary" disabled={paused} />
          <NewInvoiceButton />
        </span>
      </div>
      <FinanceTabs current={current} />
      {children}
    </div>
  );
}

/** One figure of the strip: 12.5 px label, 26 px value, a 12.5 px line. */
export function Kpi({ label, sub, tone, children }: { label: string; sub: ReactNode; tone?: "ok" | "bad"; children: ReactNode }) {
  return (
    <div role="group" aria-label={label} className="flex min-w-0 flex-1 flex-col items-start gap-1.5 py-3.5">
      <span className="text-[12.5px] font-medium text-t3">{label}</span>
      <span className="flex min-h-[29px] flex-col items-start gap-1 text-[26px] font-semibold leading-[1.1] text-t1">{children}</span>
      <span className={cn("text-[12.5px]", tone === "ok" ? "text-ok-text" : tone === "bad" ? "text-bad" : "text-t3")}>{sub}</span>
    </div>
  );
}

export function KpiStrip({ children }: { children: ReactNode[] }) {
  return (
    <div className="grid grid-cols-2 gap-x-7 border-y border-line min-[1000px]:flex min-[1000px]:gap-7">
      {children.flatMap((child, index) => (index ? [<span key={`line-${index}`} className="hidden w-px bg-line min-[1000px]:block" />, child] : [child]))}
    </div>
  );
}

/** The strip's amounts: the first currency large, any other under it, never added together. */
export function BigAmounts({ rows, strong = true }: { rows: { currency: string; amount_minor: number | null }[]; strong?: boolean }) {
  if (rows.length === 0 || rows[0]!.amount_minor === null) return <span className="text-t3">—</span>;
  return rows.map((row, index) => row.amount_minor === null ? null : (
    <Amount key={row.currency} minor={row.amount_minor} currency={row.currency} whole
      className={cn("font-sans tracking-[-0.03em]", index > 0 && "text-[15px]")} unitClassName={index > 0 || !strong ? "text-[13px]" : "text-[24px]"} />
  ));
}

/** An amount in a table: 13 px Mono, and in Arabic the unit in 11 px. */
export function CellAmount({ minor, currency, struck, negative }: { minor: number | null | undefined; currency: string | null | undefined; struck?: boolean; negative?: boolean }) {
  const { tx } = useFinanceText();
  if (minor === null || minor === undefined || !currency) return <span className="text-[12.5px] text-t3">{tx("Hidden")}</span>;
  const tone = struck ? "text-t3" : "text-t1";
  return (
    <span className={cn("inline-flex items-baseline gap-[3px] whitespace-nowrap", struck && "line-through decoration-t3")}>
      {negative && <span className={cn("font-mono text-[13px] font-medium", tone)}>−</span>}
      <Amount minor={minor} currency={currency} whole className={cn("text-[13px] font-medium", tone)} unitClassName={cn("text-[11px] font-medium", tone)} />
    </span>
  );
}

/** The first letters of the first two words ("Sample Client 01" is SC), as the board's avatars. */
function clientLetters(name: string): string {
  const words = name.trim().split(/\s+/);
  return (words.length > 1 ? words[0]!.slice(0, 1) + words[1]!.slice(0, 1) : name.slice(0, 2)).toUpperCase();
}

/** The client of a row. `sub` is what its hidden columns say, on a window too narrow for them. */
export function ClientCell({ name, sub }: { name: string; sub?: ReactNode }) {
  return (
    <div role="cell" className="flex min-w-0 items-center gap-2.5">
      <span aria-hidden="true" className="flex size-[26px] flex-none items-center justify-center rounded-full bg-track font-sans text-[11px] font-semibold text-t2">{clientLetters(name)}</span>
      <span className="flex min-w-0 flex-col gap-1">
        <span dir="auto" title={name} className="max-w-full self-start truncate text-[13.5px] font-medium text-t1 ar:text-[14px]">{name}</span>
        {sub}
      </span>
    </div>
  );
}

/** The board's table: a hairline box of radius 12, a 12 px head, rows of radius 10 with 2 px between them, and a foot. */
export function ListTable({ label, cols, head, foot, children }: { label: string; cols: string; head: ReactNode; foot?: ReactNode; children: ReactNode }) {
  return (
    <div role="table" aria-label={label} className="rounded-xl border border-line px-1.5 pt-1.5">
      <div role="row" className={cn("grid gap-x-3 border-b border-line px-3.5 py-2.5 max-[760px]:hidden", cols)}>{head}</div>
      <div role="rowgroup" className={cn("flex flex-col gap-0.5 pt-1", foot === undefined && "pb-1.5")}>{children}</div>
      {foot !== undefined && <div className="mt-1.5 flex flex-wrap items-center gap-2 border-t border-line px-3.5 py-3 text-meta text-t3">{foot}</div>}
    </div>
  );
}

export function Head({ children, end, className, sort }: { children?: ReactNode; end?: boolean; className?: string; /** The column the list is sorted by: a press turns it round. */ sort?: { down: boolean; turn: () => void } }) {
  const { tx } = useFinanceText();
  return (
    <div role="columnheader" aria-sort={sort ? (sort.down ? "descending" : "ascending") : undefined}
      className={cn("flex min-w-0 items-center gap-1 whitespace-nowrap text-[12px] text-t3 ar:text-[12.5px]", sort ? "font-semibold text-t2" : "font-medium", end && "justify-end", className)}>
      {sort ? <Button variant="bare" size="bare" onClick={sort.turn} title={tx("Turn the order round")} className="gap-1 text-[12px]! font-semibold text-t2 ar:text-[12.5px]!">{children}<ArrowUpDown aria-hidden="true" strokeWidth={1.75} className="size-3" /></Button> : children}
    </div>
  );
}

export function ListRow({ cols, tall, tone, active, rowRef, onOpen, children }: { cols: string; tall?: boolean; tone?: "warn"; active?: boolean; rowRef?: (element: HTMLElement | null) => void; onOpen?: () => void; children: ReactNode }) {
  return (
    <div role="row" ref={rowRef} onClick={onOpen} aria-selected={active || undefined}
      className={cn("grid items-center gap-x-3 rounded-lg px-3.5 max-[760px]:grid-cols-[minmax(0,1fr)_auto_24px] max-[760px]:py-2.5", tall ? "min-h-[50px]" : "min-h-12", tone === "warn" ? "bg-warn-tint" : active ? "bg-brand-soft" : onOpen && "hover:bg-brand-soft", onOpen && "cursor-pointer", cols)}>
      {children}
    </div>
  );
}

export function RowMenu({ of, children }: { /** The row's name, for a screen reader. */ of: string; children: ReactNode }) {
  const { tx } = useFinanceText();
  return (
    <div role="cell" className="flex justify-end" onClick={(event) => event.stopPropagation()}>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <Button variant="ghost" size="icon" aria-label={`${tx("Actions")} ${of}`} className="size-6 text-t3 opacity-70 hover:opacity-100 focus-visible:opacity-100 aria-expanded:opacity-100"><MoreHorizontal aria-hidden="true" strokeWidth={1.75} className="size-3.5" /></Button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end">{children}</DropdownMenuContent>
      </DropdownMenu>
    </div>
  );
}

/** The search of the board: 260 px, with its "/" key. It asks a moment after the last letter. */
export function ClientSearch({ value, onChange }: { value: string; onChange: (value: string) => void }) {
  const { tx } = useFinanceText();
  const [text, setText] = useState(value);
  const field = useRef<HTMLInputElement>(null);
  const latest = useRef(onChange);
  latest.current = onChange;
  useEffect(() => {
    if (text.trim() === value) return;
    const timer = window.setTimeout(() => latest.current(text.trim()), 300);
    return () => window.clearTimeout(timer);
  }, [text, value]);
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "/" || event.ctrlKey || event.metaKey || event.altKey || isTypingTarget(event.target)) return;
      event.preventDefault();
      field.current?.focus();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  return (
    <div className="relative ms-auto w-[260px] max-w-full max-[760px]:w-full">
      <Input ref={field} type="search" aria-label={tx("Search by client")} placeholder={tx("Search by client")} value={text} onChange={(event) => setText(event.target.value)} className="h-8 w-full pe-10" />
      <kbd aria-hidden="true" className="pointer-events-none absolute end-2.5 top-1/2 -translate-y-1/2 rounded-[5px] border border-line-panel bg-soft px-1.5 py-0.5 font-mono text-[11px] font-normal leading-normal text-t3">/</kbd>
    </div>
  );
}

/** The red banner of a page that could not be read, with the paused Record payment, as the board draws it. */
export function FinanceError({ onRetry }: { onRetry: () => void }) {
  const { tx } = useFinanceText();
  return (
    <div role="alert" className="flex flex-wrap items-start gap-3.5 rounded-lg bg-bad-tint p-4">
      <span aria-hidden="true" className="flex size-8 flex-none items-center justify-center text-bad"><TriangleAlert strokeWidth={1.75} className="size-4" /></span>
      <div className="flex min-w-[200px] flex-1 flex-col gap-[5px]">
        <span className="text-[14.5px] font-semibold text-bad">{tx("We could not load finance")}</span>
        <span className="text-[12.5px] leading-[1.65] text-t2">{tx("Your records are safe. Recording a payment is paused until this loads, so nothing is entered twice.")}</span>
        <span className="text-[12px] text-t3">{tx("Trying again by itself in 10 seconds…")}</span>
      </div>
      <span className="flex gap-2">
        <Button size="compact" onClick={onRetry}><RotateCw aria-hidden="true" strokeWidth={1.75} className="size-3" />{tx("Try again · section")}</Button>
        <Button size="compact" variant="secondary" disabled>{tx("Record payment · rule")}</Button>
      </span>
    </div>
  );
}

/** A list longer than one answer: which rows these are, and the step to the next ones. */
export function Pager({ offset, shown, more, onOffset }: { offset: number; shown: number; more: boolean; onOffset: (offset: number) => void }) {
  const { tx } = useFinanceText();
  if (!offset && !more) return null;
  return (
    <span className="ms-auto flex items-center gap-2">
      <span>{tx("Rows {from} to {to}", { from: offset + 1, to: offset + shown })}</span>
      <Button size="compact" variant="secondary" disabled={!offset} onClick={() => onOffset(Math.max(0, offset - 200))}>{tx("Previous")}</Button>
      <Button size="compact" variant="secondary" disabled={!more} onClick={() => onOffset(offset + 200)}>{tx("Next")}</Button>
    </span>
  );
}
