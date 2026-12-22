import type { ReactNode } from "react";

import { useT } from "@/i18n";

import { StatusBadge } from "@/components/ui/status-badge";
import { cn } from "@/lib/utils";

/** The artboard: 1440 px wide, Paper behind a white panel, radius 14 (every design board uses this frame). */
export function Board({ eyebrow, title, subtitle, badge, children }: { eyebrow: string; title: string; subtitle: string; badge: string; children: ReactNode }) {
  return (
    <div className="box-border w-[1440px] bg-canvas p-2 text-t1 antialiased [line-height:normal]">
      <div className="box-border rounded-[14px] border border-line-panel bg-surface px-14 pb-5 pt-11">
        <div className="flex items-end gap-4 pb-[34px]">
          <div className="flex flex-col gap-2.5">
            <span className="font-mono text-[11.5px] font-medium tracking-[0.08em] text-t3 ar:font-sans ar:text-[12.5px] ar:tracking-normal">{eyebrow}</span>
            <h1 className="m-0 text-[34px] font-semibold leading-[1.05] tracking-[-0.035em] text-t1 ar:text-[32px] ar:leading-[1.3] ar:tracking-normal">{title}</h1>
            <p className="m-0 text-[15px] leading-[1.7] text-t3">{subtitle}</p>
          </div>
          <div className="ms-auto flex items-center gap-2"><StatusBadge tone="blue">{badge}</StatusBadge></div>
        </div>
        {children}
      </div>
    </div>
  );
}

/** One band of a board: a 240 px description column and the content, 48 px apart. */
export function BoardSection({ title, note, first, children }: { title: string; note: string; first?: boolean; children: ReactNode }) {
  return (
    <section className={cn("grid grid-cols-[240px_minmax(0,1fr)] gap-x-12 py-10", !first && "border-t border-line")}>
      <div className="flex flex-col gap-2 pe-2">
        <h2 className="m-0 text-[13px] font-semibold text-t1 ar:text-[14px]">{title}</h2>
        <p className="m-0 text-[12.5px] leading-[1.65] text-t3 ar:text-[13px]">{note}</p>
      </div>
      <div className="flex min-w-0 flex-col gap-7">{children}</div>
    </section>
  );
}

/** A small caption above a sample (12 px, 500, muted, 10 px gap). */
/** A mono number or hint: Geist Mono, tabular, always left to right. */
export function Mono({ children, className }: { children: ReactNode; className?: string }) {
  return <span dir="ltr" className={cn("inline-block whitespace-nowrap font-mono tabular-nums [unicode-bidi:isolate]", className)}>{children}</span>;
}

/** An amount of money: "EGP 12,000" in English; in Arabic the number stays mono and Latin, with the unit ج.م after it in the sans face. */
export function Money({ amount, num, unit, className }: { amount: string; num: string; unit: string; className?: string }) {
  const { language } = useT();
  if (language !== "ar") return <Mono className={cn(num, className)}>{`EGP ${amount}`}</Mono>;
  return <span className={cn("inline-flex items-baseline gap-[5px] whitespace-nowrap", className)}><Mono className={num}>{amount}</Mono><span className={unit}>ج.م</span></span>;
}

export function Caption({ children }: { children: ReactNode }) {
  return <div className="mb-2.5 text-[12px] font-medium text-t3">{children}</div>;
}
