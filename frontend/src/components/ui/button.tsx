import * as React from "react";
import { Slot } from "@radix-ui/react-slot";
import { cva, type VariantProps } from "class-variance-authority";

import { cn } from "@/lib/utils";

/**
 * The v3 buttons (DS_V3_SPEC.md): 28 px tall, radius 7, 12.5 px/500. Primary is black (white in dark) with the inverse
 * text, secondary is white with a 1 px line and t2 text, ghost is text only. `page` is the 36 px size for a page header's
 * actions. The older variants stay for the screens not yet moved to v3.
 */
const buttonVariants = cva(
  "inline-flex items-center justify-center gap-[7px] whitespace-nowrap rounded-md border border-transparent text-btn font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-surface disabled:pointer-events-none disabled:opacity-45",
  {
    variants: {
      variant: {
        /* No look of its own: a control that draws itself (segmented option, select trigger) but is still the one Button element. */
        bare: "",
        default: "bg-action text-action-foreground hover:brightness-[1.12] dark:hover:brightness-[0.92]",
        secondary: "border border-line-panel bg-surface text-t2 hover:bg-soft",
        ghost: "text-t2 hover:bg-soft",
        /* Danger: a red outline that fills only on hover. Danger-confirm is the ONLY red fill in the panel (the second step of a dangerous action). */
        danger: "border border-bad bg-surface text-bad hover:bg-bad-tint",
        dangerConfirm: "bg-bad-fill text-bad-fill-foreground hover:brightness-[1.12] dark:hover:brightness-[0.92]",
        destructive: "bg-bad-fill text-bad-fill-foreground hover:brightness-[1.12] dark:hover:brightness-[0.92]",
        outline: "border border-line bg-surface text-t2 hover:bg-soft hover:text-t1",
        link: "text-primary-text underline-offset-4 hover:underline",
        success: "bg-green-600 text-white hover:bg-green-500",
        purple: "bg-primary-strong text-primary-foreground hover:bg-primary-strong/90",
      },
      size: {
        default: "h-7 px-3",
        sm: "h-7 px-2.5",
        lg: "h-9 px-4 text-sm",
        page: "h-9 px-4 text-sm",
        icon: "size-7",
        /* panel v2 sizes: Small 24 px / 12 px text, Large 34 px / 13.5 px text (Medium is the default) */
        compact: "h-6 px-[9px] text-[12px]!",
        large: "h-[34px] px-4 text-[13.5px]!",
        bare: "",
      },
    },
    defaultVariants: {
      variant: "default",
      size: "default",
    },
  }
);

export interface ButtonProps
  extends React.ButtonHTMLAttributes<HTMLButtonElement>,
    VariantProps<typeof buttonVariants> {
  asChild?: boolean;
  /** Busy: a spinner before the label, the colours kept (not dimmed), clicks ignored, aria-busy for a screen reader. */
  loading?: boolean;
}

const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant, size, asChild = false, loading = false, children, disabled, ...props }, ref) => {
    if (asChild) {
      return <Slot className={cn(buttonVariants({ variant, size, className }))} ref={ref} {...props}>{children}</Slot>;
    }
    return (
      <button
        className={cn(buttonVariants({ variant, size, className }), loading && "disabled:opacity-100")}
        ref={ref}
        disabled={disabled || loading}
        aria-busy={loading || undefined}
        {...props}
      >
        {loading && (
          <svg aria-hidden="true" width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" className="animate-spin motion-reduce:animate-none">
            <path d="M12 3a9 9 0 1 0 9 9" />
          </svg>
        )}
        {children}
      </button>
    );
  }
);
Button.displayName = "Button";

export { Button };
