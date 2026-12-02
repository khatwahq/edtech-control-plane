import { cva, type VariantProps } from "class-variance-authority";

import symbolUrl from "@/assets/brand/khatwa-k.svg";
import { PRODUCT_LABEL } from "@/lib/brand";
import { cn } from "@/lib/utils";

// Clear space around the whole mark is at least 25% of the symbol height (docs/BRAND.md): the padding is derived from
// the same --brand-symbol variable that sizes the symbol, so the two can never drift apart.
const markStyles = cva("inline-flex items-center gap-[calc(var(--brand-symbol)*0.3)] p-[calc(var(--brand-symbol)*0.25)]", {
  variants: {
    size: {
      sm: "[--brand-symbol:1.75rem]",
      lg: "[--brand-symbol:2.5rem]",
    },
  },
  defaultVariants: { size: "sm" },
});

export interface BrandMarkProps extends VariantProps<typeof markStyles> {
  className?: string;
}

/**
 * The K symbol and the product label. The text is the accessible name, so the symbol is decorative (empty alt).
 * The label comes from the single PRODUCT_LABEL constant.
 */
export function BrandMark({ size, className }: BrandMarkProps) {
  return (
    <span className={cn(markStyles({ size }), className)}>
      <img src={symbolUrl} alt="" aria-hidden="true" className="h-(--brand-symbol) w-(--brand-symbol) shrink-0" />
      <span className="font-brand text-[length:calc(var(--brand-symbol)*0.6)] leading-none font-extrabold text-ink">
        {PRODUCT_LABEL}
      </span>
    </span>
  );
}
