import { TriangleAlert } from "lucide-react";

import { cn } from "@/lib/utils";

/** What went wrong on a sign-in page, said once above the button: the board's red note. */
export function AuthProblem({ message, className }: { message?: string | null; className?: string }) {
  if (!message) return null;
  return (
    <p role="alert" className={cn("m-0 flex items-start gap-2.5 rounded-[10px] bg-bad-tint px-3.5 py-3 text-[12.5px] leading-[1.65] text-bad ar:text-[13px]", className)}>
      <TriangleAlert aria-hidden="true" strokeWidth={1.75} className="mt-[3px] size-[15px] shrink-0" /><span className="min-w-0">{message}</span>
    </p>
  );
}
