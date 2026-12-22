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
  "inline-flex items-center justify-center gap-1.5 whitespace-nowrap rounded-md text-btn font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-1 focus-visible:ring-offset-surface disabled:pointer-events-none disabled:opacity-50",
  {
    variants: {
      variant: {
        /* No look of its own: a control that draws itself (segmented option, select trigger) but is still the one Button element. */
        bare: "",
        default: "bg-action text-action-foreground hover:bg-action-hover",
        secondary: "border border-line bg-surface text-t2 hover:bg-soft hover:text-t1",
        ghost: "text-t2 hover:bg-soft hover:text-t1",
        /* Danger: a red outline that fills only on hover. Danger-confirm is the ONLY red fill in the panel (the second step of a dangerous action). */
        danger: "border border-bad/40 bg-surface text-bad hover:bg-bad-tint",
        dangerConfirm: "bg-bad-fill text-white hover:bg-bad-fill/90",
        destructive: "bg-destructive text-destructive-foreground hover:bg-destructive/90",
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
  /** Busy: the button keeps its width, shows a spinner, ignores clicks and says so to a screen reader (aria-busy). */
  loading?: boolean;
}

const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant, size, asChild = false, loading = false, children, disabled, ...props }, ref) => {
    if (asChild) {
      return <Slot className={cn(buttonVariants({ variant, size, className }))} ref={ref} {...props}>{children}</Slot>;
    }
    return (
      <button
        className={cn(buttonVariants({ variant, size, className }), loading && "relative")}
        ref={ref}
        disabled={disabled || loading}
        aria-busy={loading || undefined}
        {...props}
      >
        {loading && <span aria-hidden="true" className="absolute inset-0 flex items-center justify-center"><span className="size-3.5 animate-spin rounded-full border-2 border-current border-t-transparent" /></span>}
        {loading ? <span className="invisible inline-flex items-center gap-1.5">{children}</span> : children}
      </button>
    );
  }
);
Button.displayName = "Button";

export { Button };
