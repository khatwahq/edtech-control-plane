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
        default: "bg-action text-action-foreground hover:bg-action-hover",
        secondary: "border border-line bg-surface text-t2 hover:bg-soft hover:text-t1",
        ghost: "text-t2 hover:bg-soft hover:text-t1",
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
}

const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  ({ className, variant, size, asChild = false, ...props }, ref) => {
    const Comp = asChild ? Slot : "button";
    return (
      <Comp
        className={cn(buttonVariants({ variant, size, className }))}
        ref={ref}
        {...props}
      />
    );
  }
);
Button.displayName = "Button";

export { Button };
