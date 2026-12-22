import type { ReactNode } from "react";
import { X } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Dot, type Status } from "@/components/ds/Dot";
import { cn } from "@/lib/utils";

/**
 * Panel v2 toast: a status dot beside the title, one line of detail, the buttons under it. The close button is always there; good news leaves after
 * 6 seconds, errors and due-now stay (the caller decides). `progress` draws the segmented step bar.
 */
export function PanelToast({ status, title, detail, actions, progress, closeLabel, className }: {
  status: Status | "info";
  title: ReactNode;
  detail?: ReactNode;
  actions?: ReactNode;
  progress?: ReactNode;
  closeLabel: string;
  className?: string;
}) {
  return (
    <div role="status" className={cn("box-border flex w-full flex-col gap-2.5 rounded-xl border border-line-panel bg-surface px-4 py-3.5 shadow-float", className)}>
      <div className="flex items-start gap-2.5">
        {status === "info" ? <span aria-hidden="true" className="mt-1.5 size-[7px] shrink-0 rounded-full bg-primary" /> : <Dot status={status} className="mt-1.5" />}
        <div className="min-w-0 flex-1">
          <div className="text-[14px] font-medium leading-[1.5] text-t1">{title}</div>
          {detail && <div className="mt-0.5 text-[12.5px] leading-[1.6] text-t3">{detail}</div>}
        </div>
        <Button variant="ghost" size="icon" className="-me-[5px] size-6" aria-label={closeLabel}><X aria-hidden="true" strokeWidth={1.75} className="size-3.5" /></Button>
      </div>
      {actions && <div className="flex flex-wrap items-center gap-1.5">{actions}</div>}
      {progress}
    </div>
  );
}
