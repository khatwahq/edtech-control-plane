import type { ReactNode } from "react";
import { ArrowRight } from "lucide-react";
import { Link } from "react-router";

import { cn } from "@/lib/utils";

/** A card of the client hub: a hairline box, radius 12, a 14 px title and an optional action on the end. */
export function Card({ title, action, children }: { title: ReactNode; action?: ReactNode; children: ReactNode }) {
  return (
    <section className="flex min-w-0 flex-col gap-3.5 rounded-xl border border-line p-[18px]">
      <div className="flex items-center gap-2.5">
        <h2 className="m-0 text-[14px] font-semibold text-t1 ar:text-[15px]">{title}</h2>
        {action && <span className="ms-auto">{action}</span>}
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
    <div className={cn("flex min-h-[38px] items-center gap-3", !first && "border-t border-line")}>
      <span className="w-[120px] flex-none text-[12.5px] text-t3 ar:text-[13px]">{label}</span>
      <span className="inline-flex min-w-0 items-center">{children}</span>
    </div>
  );
}

/** What the API does not return yet: a quiet state in the board's empty-state style, never an invented number. */
export function NotAvailable({ children }: { children: ReactNode }) {
  return <span className="text-[12.5px] text-t3 ar:text-[13px]">{children}</span>;
}

/** One KPI of the Overview strip; the board's Stat: label, a big value and a line under it (`tone` colours that line). */
export function Stat({ label, value, sub, tone, subTitle }: { label: string; value: ReactNode; sub: ReactNode; tone?: "ok" | "bad"; subTitle?: string }) {
  return (
    <div className="flex min-w-0 flex-1 flex-col items-start gap-1.5 py-3.5">
      <span className="text-[12.5px] font-medium text-t3 ar:text-[13px]">{label}</span>
      <span className="whitespace-nowrap text-[26px] font-semibold leading-[1.1] tracking-[-0.03em] text-t1">{value}</span>
      <span title={subTitle} className={cn("max-w-full text-[12.5px] ar:text-[13px]", subTitle && "flex", tone === "ok" ? "text-ok-text" : tone === "bad" ? "text-bad" : "text-t3")}>{sub}</span>
    </div>
  );
}
