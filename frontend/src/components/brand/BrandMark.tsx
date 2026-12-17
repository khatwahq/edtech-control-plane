import { cva, type VariantProps } from "class-variance-authority";

import symbolUrl from "@/assets/brand/khatwa-k.svg";
import { useT } from "@/i18n";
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
  sidebar?: boolean;
  showLabel?: boolean;
  /** On the primary-colour sign-in panel: the symbol on a white disc, the label in white (the CRM's Logo variant="light"). */
  light?: boolean;
}

/**
 * The brand mark is ONE swappable asset: the symbol is `assets/brand/khatwa-k.svg` (its colour lives in the file) and
 * every place that shows it, the sidebar included, goes through this component. The shell writes no brand colour;
 * swapping the brand later is a change to that one file (and the wordmark text in the catalogue).
 *
 * The K symbol and the product label. The text is the accessible name, so the symbol is decorative (empty alt).
 * The label comes from the single PRODUCT_LABEL constant.
 */
export function BrandMark({ size, className, sidebar, showLabel = true, light }: BrandMarkProps) {
  const { t } = useT();
  if (light) {
    return (
      <span className={cn("inline-flex items-center gap-2", className)}>
        <span className="rounded-full bg-white flex items-center justify-center w-12 h-12">
          <img src={symbolUrl} alt="" aria-hidden="true" className="w-8 h-8" />
        </span>
        {showLabel && <span className="font-bold text-2xl text-white">{PRODUCT_LABEL}</span>}
      </span>
    );
  }
  if (sidebar) {
    // the sidebar's mark (DS v3): the K at 20 px and the short wordmark in 14 px/600
    return (
      <span className={cn("inline-flex items-center gap-[9px]", className)}>
        <img src={symbolUrl} alt="" aria-hidden="true" className="size-5 shrink-0" />
        {showLabel && <span className="text-sm font-semibold text-t1">{t("brand.wordmark")}</span>}
      </span>
    );
  }
  return (
    <span className={cn(markStyles({ size }), className)}>
      <img src={symbolUrl} alt="" aria-hidden="true" className="h-(--brand-symbol) w-(--brand-symbol) shrink-0" />
      {showLabel && <span className="text-[length:calc(var(--brand-symbol)*0.6)] leading-none font-extrabold text-primary">
        {PRODUCT_LABEL}
      </span>}
    </span>
  );
}
