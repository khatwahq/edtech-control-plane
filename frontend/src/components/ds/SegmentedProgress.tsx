import { cn } from "@/lib/utils";

/** Progress as segments: 10 of 4 px with a 3 px gap, indigo when filled, the line colour when empty. */
export function SegmentedProgress({ value, total = 10, label, className }: { value: number; total?: number; label: string; className?: string }) {
  const filled = Math.max(0, Math.min(total, Math.round(value)));
  return (
    <div role="progressbar" aria-label={label} aria-valuemin={0} aria-valuemax={total} aria-valuenow={filled} className={cn("flex gap-[3px]", className)}>
      {Array.from({ length: total }, (_, index) => (
        <span key={index} data-filled={index < filled} className={cn("h-1 flex-1 rounded-[2px]", index < filled ? "bg-primary" : "bg-line")} />
      ))}
    </div>
  );
}
