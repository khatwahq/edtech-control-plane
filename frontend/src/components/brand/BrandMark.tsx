import { cva, type VariantProps } from "class-variance-authority";

import symbolCarbon from "@/assets/brand/khatwa-k-carbon.svg";
import symbolWhite from "@/assets/brand/khatwa-k-white.svg";
import wordmarkCarbon from "@/assets/brand/khatwa-wordmark-carbon.svg";
import wordmarkWhite from "@/assets/brand/khatwa-wordmark-white.svg";
import { usePreferences } from "@/i18n";
import { PRODUCT_LABEL } from "@/lib/brand";
import { cn } from "@/lib/utils";

// Clear space around the whole mark is at least 25% of the symbol height (docs/BRAND.md): the padding is derived from
// the same --brand-symbol variable that sizes the mark, so the two can never drift apart.
const markStyles = cva("inline-flex items-center p-[calc(var(--brand-symbol)*0.25)]", {
  variants: {
    size: {
      sm: "[--brand-symbol:1.5rem]",
      lg: "[--brand-symbol:2rem]",
    },
  },
  defaultVariants: { size: "sm" },
});

export interface BrandMarkProps extends VariantProps<typeof markStyles> {
  className?: string;
  /** The sidebar's mark: the wordmark at 18 px, with no clear-space padding (the sidebar lays it out). */
  sidebar?: boolean;
  /** false = the k symbol alone (a collapsed sidebar, a narrow header). The default is the full wordmark. */
  showLabel?: boolean;
  /** On the coloured sign-in panel: the white variants, whatever the theme. */
  light?: boolean;
}

/**
 * The brand mark is ONE swappable place: the wordmark (the K and "khatwa") and the k symbol alone each come as a Carbon
 * file and a white file in `assets/brand/`, and every screen that shows the brand, the sidebar and the sign-in included,
 * goes through this component. The variant is chosen by the theme (white in dark mode, or on a coloured panel), never by
 * a CSS filter. The shell writes no brand colour.
 *
 * The wordmark is an image named PRODUCT_LABEL; the symbol alone is decorative (empty alt), so a link around it needs its
 * own label. The label comes from the single PRODUCT_LABEL constant.
 */
export function BrandMark({ size, className, sidebar, showLabel = true, light }: BrandMarkProps) {
  const { theme } = usePreferences();
  const white = light || theme === "dark";
  const symbol = showLabel ? null : (white ? symbolWhite : symbolCarbon);
  if (sidebar) {
    return symbol
      ? <img src={symbol} alt="" aria-hidden="true" className={cn("size-5 shrink-0", className)} />
      : <img src={white ? wordmarkWhite : wordmarkCarbon} alt={PRODUCT_LABEL} className={cn("h-[18px] w-auto shrink-0", className)} />;
  }
  return (
    <span className={cn(markStyles({ size }), className)}>
      {symbol
        ? <img src={symbol} alt="" aria-hidden="true" className="h-(--brand-symbol) w-auto shrink-0" />
        : <img src={white ? wordmarkWhite : wordmarkCarbon} alt={PRODUCT_LABEL} className="h-(--brand-symbol) w-auto shrink-0" />}
    </span>
  );
}
