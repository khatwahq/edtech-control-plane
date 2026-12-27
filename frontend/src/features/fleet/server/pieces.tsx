import { Check, Copy, HelpCircle, TriangleAlert, X } from "lucide-react";
import type { ReactNode } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { StatusBadge } from "@/components/ui/status-badge";
import { cn } from "@/lib/utils";
import { Mono } from "@/pages/designV2/Board";
import { useBoardText } from "@/pages/designV2/useBoardText";

/** A label and its value, 40 px tall; the label is 168 px wide (150 in the three-card tabs, 120 on a phone). */
export function Line({ label, narrow, children }: { label: string; narrow?: boolean; children: ReactNode }) {
  return (
    <div className="flex min-h-[41px] items-center gap-3 border-t border-line py-1 first:min-h-10 first:border-t-0">
      <dt className={cn("flex-none text-[12.5px] text-t3 max-[640px]:w-[120px]", narrow ? "w-[150px]" : "w-[168px]")}>{label}</dt>
      <dd className="m-0 inline-flex min-w-0 flex-wrap items-center gap-2">{children}</dd>
    </div>
  );
}
export const Lines = ({ children }: { children: ReactNode }) => <dl className="m-0 flex flex-col">{children}</dl>;
export const Value = ({ children }: { children: string }) => <Mono className="whitespace-normal break-all text-[13px] font-medium text-t1">{children}</Mono>;
export const Words = ({ children }: { children: ReactNode }) => <span className="text-[13.5px] font-medium text-t1">{children}</span>;

/** A value nobody stored: said in words, never a zero or an invented figure. */
export function Missing({ children = "Not recorded" }: { children?: string }) {
  const tx = useBoardText();
  return <span className="text-[12.5px] text-t3">{tx(children)}</span>;
}

export function CopyButton({ value, label }: { value: string; label: string }) {
  const tx = useBoardText();
  return (
    <Button type="button" variant="bare" size="bare" aria-label={`${tx("Copy")}: ${label}`} className="text-t3 hover:text-t1"
      onClick={() => void navigator.clipboard.writeText(value).then(() => toast.success(tx("Copied")), () => toast.error(tx("Could not copy")))}>
      <Copy aria-hidden="true" strokeWidth={1.75} className="size-3.5" />
    </Button>
  );
}

export function YesNo({ value, good = true, yes = "Yes", no = "No" }: { value: boolean | null; good?: boolean; yes?: string; no?: string }) {
  const tx = useBoardText();
  if (value === null) return <Missing>Not reported</Missing>;
  return <StatusBadge dot tone={value === good ? "ok" : "warn"}>{tx(value ? yes : no)}</StatusBadge>;
}

const MARK = {
  ok: ["bg-success", Check], warn: ["bg-warning", TriangleAlert], bad: ["bg-bad", X], none: ["bg-t3", HelpCircle],
} as const;
export type Mark = keyof typeof MARK;

/** One health check: a round mark, its name, one sentence, and what can be done about it. */
export function CheckLine({ mark, name, text, action }: { mark: Mark; name: string; text: string; action?: ReactNode }) {
  const [colour, Icon] = MARK[mark];
  return (
    <li className="flex min-h-[57px] items-center gap-3 border-t border-line py-1.5 first:min-h-14 first:border-t-0">
      <span aria-hidden="true" className={cn("flex size-5 flex-none items-center justify-center rounded-full text-surface", colour)}><Icon strokeWidth={2.5} className="size-3" /></span>
      <span className="flex min-w-0 flex-col gap-0.5"><span className="text-[13.5px] font-medium text-t1">{name}</span><span className="text-[12px] leading-[1.5] text-t3">{text}</span></span>
      {action && <span className="ms-auto flex-none">{action}</span>}
    </li>
  );
}

/** A list in the board's frame: a header row, rows of one height, and a line under them. */
export function Grid({ label, columns, heads, rows, foot }: { label: string; columns: string; heads: string[]; rows: { key: string; cells: ReactNode[] }[]; foot?: ReactNode }) {
  const grid = cn("grid min-w-[640px] items-center gap-x-3 px-3.5", columns);
  return (
    <div className="rounded-xl border border-line p-1.5 pb-0">
      <div className="overflow-x-auto"><div role="table" aria-label={label}>
        <div role="rowgroup"><div role="row" className={cn(grid, "border-b border-line py-2.5")}>{heads.map((head, index) => <div key={index} role="columnheader" className="whitespace-nowrap text-[12px] font-medium text-t3">{head}</div>)}</div></div>
        <div role="rowgroup" className="flex flex-col gap-0.5 py-1">
          {rows.map((row) => <div key={row.key} role="row" className={cn(grid, "min-h-12")}>{row.cells.map((cell, index) => <div key={index} role="cell" className="min-w-0 text-[12.5px] text-t2">{cell}</div>)}</div>)}
        </div>
      </div></div>
      {foot && <div className="flex flex-wrap items-center gap-3 border-t border-line px-3.5 py-3 text-[12.5px] text-t3">{foot}</div>}
    </div>
  );
}

/** Previous and Next under a list of several pages. */
export function Pager({ page, more, onPage }: { page: number; more: boolean; onPage: (page: number) => void }) {
  const tx = useBoardText();
  if (page === 1 && !more) return null;
  return (
    <span className="ms-auto inline-flex gap-2">
      <Button type="button" variant="secondary" size="compact" disabled={page === 1} onClick={() => onPage(page - 1)}>{tx("Previous")}</Button>
      <Button type="button" variant="secondary" size="compact" disabled={!more} onClick={() => onPage(page + 1)}>{tx("Next")}</Button>
    </span>
  );
}
