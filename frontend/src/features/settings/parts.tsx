import { Lock } from "lucide-react";
import type { ReactNode } from "react";

import { StatusBadge } from "@/components/ui/status-badge";

export const LABEL = "text-[13px] font-medium text-t1";
export const HINT = "m-0 text-[12.5px] leading-[1.65] text-t3";

/** The Settings boards' two columns: the main cards, and a 380 px one beside them on a wide window. */
export function Columns({ children }: { children: ReactNode }) {
  return <div className="grid grid-cols-1 items-start gap-6 min-[1240px]:grid-cols-[minmax(0,1fr)_380px]">{children}</div>;
}

export function Card({ title, action, children }: { title: string; action?: ReactNode; children: ReactNode }) {
  return (
    <section aria-label={title} className="flex min-w-0 flex-col gap-4 rounded-xl border border-line p-[18px]">
      <div className="flex min-h-6 items-center gap-2.5"><h2 className="m-0 text-[15px] font-semibold text-t1">{title}</h2>{action && <span className="ms-auto">{action}</span>}</div>
      {children}
    </section>
  );
}

/** A value of the whole panel that nobody changes from here: shown with a lock. */
export function Fixed({ label, hint, children }: { label: string; hint: string; children: ReactNode }) {
  return (
    <div className="flex min-w-0 flex-col gap-2">
      <span className={LABEL}>{label}</span>
      <StatusBadge className="w-fit"><Lock aria-hidden="true" strokeWidth={1.75} className="size-3" />{children}</StatusBadge>
      <p className={HINT}>{hint}</p>
    </div>
  );
}
