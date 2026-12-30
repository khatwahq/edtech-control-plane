import * as React from "react"

import { cn } from "@/lib/utils"

export type TextareaProps = React.TextareaHTMLAttributes<HTMLTextAreaElement>;

const Textarea = React.forwardRef<HTMLTextAreaElement, TextareaProps>(
  ({ className, ...props }, ref) => {
    return (
      <textarea
        className={cn(
          "flex min-h-[72px] w-full rounded-md border border-line-panel bg-surface px-2.5 py-2 text-[13.5px] ar:text-[14px] leading-[1.6] text-t1 transition-colors placeholder:text-t3 focus-visible:border-primary focus-visible:shadow-field-focus focus-visible:outline-none aria-invalid:border-bad disabled:cursor-not-allowed disabled:opacity-50",
          className
        )}
        ref={ref}
        {...props}
      />
    )
  }
)
Textarea.displayName = "Textarea"

export { Textarea }
