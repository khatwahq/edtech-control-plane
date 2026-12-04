/** Popover (Radix Popover; adapted from the reference CRM). Positioned through React's style prop (CSSOM), CSP-safe. */
import * as PopoverPrimitive from "@radix-ui/react-popover";
import type { ComponentProps } from "react";

import { cn } from "@/lib/utils";

export const Popover = PopoverPrimitive.Root;
export const PopoverTrigger = PopoverPrimitive.Trigger;
export const PopoverClose = PopoverPrimitive.Close;

export function PopoverContent({ className, align = "start", sideOffset = 6, ...props }: ComponentProps<typeof PopoverPrimitive.Content>) {
  return (
    <PopoverPrimitive.Portal>
      <PopoverPrimitive.Content
        align={align}
        sideOffset={sideOffset}
        className={cn("z-50 w-72 rounded-card border border-border bg-surface p-4 text-ink shadow-overlay outline-none", className)}
        {...props}
      />
    </PopoverPrimitive.Portal>
  );
}
