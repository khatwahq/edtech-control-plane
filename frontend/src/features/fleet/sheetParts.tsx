import { CircleAlert, CircleCheck, Info, TriangleAlert } from "lucide-react";
import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

const NOTE = {
  info: ["bg-soft", "text-t3", Info], ok: ["bg-ok-tint", "text-ok-text", CircleCheck],
  warn: ["bg-warn-tint", "text-warn-text", TriangleAlert], bad: ["bg-bad-tint", "text-bad", CircleAlert],
} as const;

/** A note inside a record's sheet: a mark and a tint for its tone, a bold line and what follows it. */
export function PartNote({ tone, title, role = "note", children }: { tone: keyof typeof NOTE; title?: string; role?: "note" | "alert"; children?: ReactNode }) {
  const [box, mark, Icon] = NOTE[tone];
  return (
    <div role={role} className={cn("flex items-start gap-2.5 rounded-lg px-3.5 py-3 text-[12.5px] leading-[1.65] text-t1", box)}>
      <Icon aria-hidden="true" strokeWidth={1.75} className={cn("mt-[3px] size-3.5 flex-none", mark)} />
      <div className="flex min-w-0 flex-col gap-1">{title && <p className="m-0 font-semibold">{title}</p>}{children}</div>
    </div>
  );
}

/** One part of a record's sheet, under its own heading and a line. */
export function Part({ id, title, hint, children }: { id: string; title: string; hint?: string; children?: ReactNode }) {
  return (
    <section aria-labelledby={`${id}-heading`} className="flex flex-col items-stretch gap-3 border-t border-line pt-[18px]">
      <div className="flex flex-col gap-1">
        <h3 id={`${id}-heading`} className="m-0 text-[14px] font-semibold text-t1">{title}</h3>
        {hint && <p className="m-0 text-[12.5px] leading-[1.6] text-t3">{hint}</p>}
      </div>
      {children}
    </section>
  );
}

/** A record's facts: the name of each beside its value, one under the other on a phone. */
export function Facts({ children, label }: { children: ReactNode; label?: string }) {
  return <dl aria-label={label} className="m-0 flex flex-col text-[13px] leading-[1.6]">{children}</dl>;
}

export function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="grid gap-x-3 border-t border-line py-2 first:border-t-0 sm:grid-cols-[150px_minmax(0,1fr)]">
      <dt className="text-t3">{label}</dt>
      <dd className="m-0 min-w-0 break-words text-t1">{children}</dd>
    </div>
  );
}

/** What an id, a host or a tag is written in: mono, left to right, breaking anywhere on a phone. */
export const Code = ({ children, label }: { children: string; label?: string }) => (
  <code dir="ltr" aria-label={label} className="break-all font-mono text-[12.5px] text-t1">{children}</code>
);
