import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

/**
 * A number, time, date, amount or code: Western digits, Latin direction and isolated from the Arabic around it (`bdi`, forced to run in the Latin direction),
 * set in Geist Mono with tabular figures. Never put words in it: Arabic words are not set in mono.
 */
export function Num({ children, className, plain }: { children: ReactNode; className?: string; /** keep the surrounding sans face (a KPI value) */ plain?: boolean }) {
  return <bdi dir="ltr" className={cn("tabular-nums", plain && "font-sans", className)}>{children}</bdi>;
}
