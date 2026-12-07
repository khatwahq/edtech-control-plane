import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

import { type Severity, SEVERITY_LOOK } from "./severity";

/** A severity pill: "Critical", "Warning" or "Info", or the given text in that severity's colours. */
export function SeverityBadge({ severity, children, className }: { severity: Severity; children?: ReactNode; className?: string }) {
  const look = SEVERITY_LOOK[severity] ?? SEVERITY_LOOK.info;
  return (
    <span data-severity={severity}
      className={cn("inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-semibold whitespace-nowrap", look.pill, className)}>
      <span aria-hidden="true" className={cn("h-1.5 w-1.5 rounded-full", look.dot)} />
      {children ?? look.label}
    </span>
  );
}
