import type { ReactNode } from "react";
import { ArrowRight } from "lucide-react";
import { Link } from "react-router";

import { StatusBadge } from "@/components/ui/status-badge";
import { cn } from "@/lib/utils";
import { Mono } from "@/pages/designV2/Board";

/** A card of the client hub: a hairline box, radius 12, a 14 px title and an optional action on the end. */
export function Card({ title, action, children }: { title: ReactNode; action?: ReactNode; children: ReactNode }) {
  return (
    <section className="flex min-w-0 flex-col gap-3.5 rounded-xl border border-line p-[18px]">
      <div className={cn("flex flex-wrap items-center gap-2.5", action && "min-h-[21px]")}>
        <h2 className="m-0 text-[14px] font-semibold text-t1 ar:text-[14.5px]">{title}</h2>
        {action && <span className="ms-auto flex">{action}</span>}
      </div>
      {children}
    </section>
  );
}

export function TextLink({ to, children }: { to: string; children: ReactNode }) {
  return (
    <Link to={to} className="inline-flex items-center gap-1.5 text-[12.5px] font-medium text-primary-text hover:underline">
      <ArrowRight aria-hidden="true" strokeWidth={1.75} className="size-3 rtl:rotate-180" />{children}
    </Link>
  );
}

/** One label and value row of a details card. */
export function Row({ label, first, children }: { label: string; first?: boolean; children: ReactNode }) {
  return (
    <div className={cn("flex items-center gap-3", first ? "min-h-[38px]" : "min-h-[39px] border-t border-line")}>
      <span className="w-[120px] flex-none text-[12.5px] text-t3">{label}</span>
      <span className="inline-flex min-w-0 flex-1 items-center [&>*]:min-w-0">{children}</span>
    </div>
  );
}

/** A package's name as a badge; the name is the client's own text, so a long one is cut at its end, whole on hover. */
export function PackageBadge({ children }: { children: string }) {
  return <StatusBadge className="max-w-full"><span className="flex min-w-0"><span dir="auto" title={children} className="min-w-0 truncate">{children}</span></span></StatusBadge>;
}

/** What the API does not return yet: a quiet state in the board's empty-state style, never an invented number. */
export function NotAvailable({ children }: { children: ReactNode }) {
  return <span className="text-[12.5px] text-t3">{children}</span>;
}

/**
 * The row of KPIs between two hairlines. A tile is never narrower than its number, so a long amount takes a second row
 * instead of running into the next tile. The dividers are the tiles' own start edges: the first of each row is cut off.
 */
export function StatStrip({ children }: { children: ReactNode }) {
  return <div className="overflow-hidden border-y border-line"><div className="-mx-7 -mt-px flex flex-wrap">{children}</div></div>;
}

/** A value on one line that may be longer than its place: cut at its end, whole on hover. `Mono` keeps it left to right. */
export function Cut({ children, className }: { children: string; className?: string }) {
  return <span title={children} className="flex min-w-0 max-w-full"><Mono className={cn("min-w-0 truncate", className)}>{children}</Mono></span>;
}

/** One KPI of a StatStrip; the board's Stat: label, a big value and a line under it (`tone` colours that line). */
export function Stat({ label, value, sub, tone, subTitle, title }: { label: string; value: ReactNode; sub: ReactNode; tone?: "ok" | "bad"; subTitle?: string; title?: string }) {
  return (
    <div title={title} className="flex min-w-max flex-1 flex-col items-start gap-1.5 border-s border-t border-line px-7 py-3.5">
      <span className="min-w-[110px] text-[12.5px] font-medium text-t3">{label}</span>
      <span className="whitespace-nowrap text-[26px] font-semibold leading-[1.1] tracking-[-0.03em] text-t1">{value}</span>
      <span title={subTitle} className={cn("w-0 min-w-full text-[12.5px]", subTitle && "flex", tone === "ok" ? "text-ok-text" : tone === "bad" ? "text-bad" : "text-t3")}>{sub}</span>
    </div>
  );
}
