import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

import { Dot, type Status } from "./Dot";
import { Num } from "./Num";

/**
 * The reminder toast (spec): 340 px, radius 12, a 1 px line and the one floating shadow. An eyebrow (a status dot and a
 * mono phrase such as "DUE NOW 11:16"), the title, a meta line, then the buttons. Bottom corner, never a big panel over the page.
 */
export function ToastCard({ eyebrow, status = "neutral", time, title, meta, actions, className }: {
  eyebrow: string;
  status?: Status;
  /** A time or date after the eyebrow, in mono. */
  time?: string;
  title: ReactNode;
  meta?: ReactNode;
  actions?: ReactNode;
  className?: string;
}) {
  return (
    <div role="status" className={cn("flex w-[340px] max-w-full flex-col gap-2.5 rounded-xl border border-line-panel bg-surface px-4 py-3.5 shadow-float", className)}>
      <div className="flex items-center gap-2">
        <Dot status={status} />
        <span className="text-eyebrow font-medium uppercase tracking-eyebrow text-t3">
          {eyebrow}
          {time ? <> <Num>{time}</Num></> : null}
        </span>
      </div>
      <div className="text-row font-medium text-t1">
        {title}
        {meta ? <div className="mt-0.5 text-meta font-normal text-t3">{meta}</div> : null}
      </div>
      {actions ? <div className="flex flex-wrap gap-1.5">{actions}</div> : null}
    </div>
  );
}
