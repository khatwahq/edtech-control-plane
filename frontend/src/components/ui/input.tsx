import * as React from "react";

import { cn } from "@/lib/utils";

export type InputProps = React.InputHTMLAttributes<HTMLInputElement>;

const Input = React.forwardRef<HTMLInputElement, InputProps>(
  ({ className, type, ...props }, ref) => {
    return (
      <input
        // "text" when unset: the focus rule in index.css matches on the type.
        type={type ?? "text"}
        className={cn(
          "flex h-8 w-full rounded-md border border-line-panel bg-surface px-2.5 text-[13.5px] ar:text-[14px] text-t1 transition-colors file:border-0 file:bg-transparent file:text-[12.5px] file:font-medium file:text-t1 placeholder:text-t3 focus-visible:border-primary focus-visible:shadow-field-focus focus-visible:outline-none aria-invalid:border-bad disabled:cursor-not-allowed disabled:opacity-50",
          className
        )}
        ref={ref}
        {...props}
      />
    );
  }
);
Input.displayName = "Input";

export { Input };
