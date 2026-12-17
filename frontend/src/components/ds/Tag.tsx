import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

/** A kind tag: a neutral chip, 20 px tall, radius 5. Colour belongs to the Dot, never to the tag. */
export function Tag({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <span className={cn("inline-flex h-5 items-center whitespace-nowrap rounded-sm border border-line bg-soft px-[7px] text-chip font-medium text-t2", className)}>
      {children}
    </span>
  );
}
