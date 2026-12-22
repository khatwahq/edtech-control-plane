import { useRef, type KeyboardEvent, type ReactNode } from "react";
import { Lock } from "lucide-react";

import { cn } from "@/lib/utils";

import { Button } from "./button";

export interface SegmentOption {
  value: string;
  label: ReactNode;
  /** A locked choice stays visible with a lock; the reason is its tooltip and screen-reader text. */
  locked?: boolean;
  lockedReason?: string;
}

/**
 * Segmented control (design "Controls"): 2 to 5 choices that change the view right now. The chosen segment is a raised
 * white chip with a hairline, the others are plain text. A radio group, so the arrow keys move and a locked option is
 * skipped. Mirrors in Arabic (flex order follows the direction).
 */
export function SegmentedControl({ value, onValueChange, options, label, size = "md", className }: {
  value: string;
  onValueChange: (value: string) => void;
  options: SegmentOption[];
  label: string;
  size?: "sm" | "md";
  className?: string;
}) {
  const refs = useRef<(HTMLButtonElement | null)[]>([]);
  const enabled = options.map((option, index) => (option.locked ? -1 : index)).filter((index) => index >= 0);
  function onKeyDown(event: KeyboardEvent<HTMLButtonElement>, index: number) {
    const rtl = getComputedStyle(event.currentTarget).direction === "rtl";
    const forward = event.key === "ArrowRight" ? !rtl : event.key === "ArrowLeft" ? rtl : event.key === "ArrowDown";
    const backward = event.key === "ArrowLeft" ? !rtl : event.key === "ArrowRight" ? rtl : event.key === "ArrowUp";
    if (!forward && !backward) return;
    event.preventDefault();
    const at = enabled.indexOf(index);
    const next = enabled[(at + (forward ? 1 : enabled.length - 1)) % enabled.length];
    if (next === undefined) return;
    refs.current[next]?.focus();
    onValueChange(options[next]!.value);
  }
  return (
    <div role="radiogroup" aria-label={label} className={cn("inline-flex gap-0.5 rounded-lg bg-soft p-0.5", className)}>
      {options.map((option, index) => {
        const selected = option.value === value;
        const focusable = selected || (!enabled.includes(options.findIndex((o) => o.value === value)) && index === enabled[0]);
        return (
          <Button
            variant="bare"
            size="bare"
            key={option.value}
            ref={(node) => { refs.current[index] = node; }}
            type="button"
            role="radio"
            aria-checked={selected}
            aria-disabled={option.locked || undefined}
            title={option.locked ? option.lockedReason : undefined}
            tabIndex={focusable ? 0 : -1}
            onClick={() => { if (!option.locked) onValueChange(option.value); }}
            onKeyDown={(event) => onKeyDown(event, index)}
            className={cn(
              "inline-flex items-center gap-1.5 rounded-md border px-3 text-meta transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
              size === "sm" ? "h-5" : "h-6",
              selected ? "border-line bg-surface font-semibold text-t1 shadow-sm" : "border-transparent font-medium text-t3 hover:text-t1",
              option.locked && "cursor-not-allowed opacity-55 hover:text-t3",
            )}
          >
            {option.label}
            {option.locked && <Lock aria-hidden="true" className="size-3" strokeWidth={2} />}
            {option.locked && option.lockedReason && <span className="sr-only">{option.lockedReason}</span>}
          </Button>
        );
      })}
    </div>
  );
}
