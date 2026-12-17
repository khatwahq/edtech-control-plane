import { cn } from "@/lib/utils";

export type Status = "danger" | "warning" | "success" | "neutral";

const COLOUR: Record<Status, string> = {
  danger: "bg-danger",
  warning: "bg-warning",
  success: "bg-success",
  neutral: "bg-neutral-dot",
};

/** A status dot, 7 px. Colour alone says nothing to a screen reader: give `label` where the dot stands alone. */
export function Dot({ status, label, className }: { status: Status; label?: string; className?: string }) {
  return (
    <span
      role={label ? "img" : undefined}
      aria-label={label}
      aria-hidden={label ? undefined : true}
      data-status={status}
      className={cn("inline-block size-[7px] shrink-0 rounded-full", COLOUR[status], className)}
    />
  );
}
