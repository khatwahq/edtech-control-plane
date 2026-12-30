import * as React from "react"
import * as LabelPrimitive from "@radix-ui/react-label"
import { cva, type VariantProps } from "class-variance-authority"

import { cn } from "@/lib/utils"

const labelVariants = cva(
  "text-meta font-medium leading-normal text-t2 peer-disabled:cursor-not-allowed peer-disabled:opacity-70"
)

const Label = React.forwardRef<
  React.ElementRef<typeof LabelPrimitive.Root>,
  React.ComponentPropsWithoutRef<typeof LabelPrimitive.Root> &
    VariantProps<typeof labelVariants> & { /** A muted star after the label, as the boards draw it (drawn only: the name stays the label). */ required?: boolean }
>(({ className, required, ...props }, ref) => (
  <LabelPrimitive.Root
    ref={ref}
    className={cn(labelVariants(), required && "after:ms-1 after:text-t3 after:content-['*']", className)}
    {...props}
  />
))
Label.displayName = LabelPrimitive.Root.displayName

/** A label's row: the label at the start and, when there is one, a small link at the end. */
function LabelRow({ end, children }: { end?: React.ReactNode; children: React.ReactNode }) {
  return end ? <div className="flex w-full min-w-0 flex-wrap items-baseline justify-between gap-x-2">{children}{end}</div> : <>{children}</>
}

export { Label, LabelRow }
