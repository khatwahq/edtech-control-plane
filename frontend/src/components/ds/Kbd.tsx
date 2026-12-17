import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

/** A key hint: Geist Mono 11 px, 1 px line, radius 5. */
export function Kbd({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <kbd dir="ltr" className={cn("inline-block rounded-sm border border-line bg-kbd-surface px-1.5 py-0.5 font-mono text-kbd leading-none text-t3", className)}>
      {children}
    </kbd>
  );
}
