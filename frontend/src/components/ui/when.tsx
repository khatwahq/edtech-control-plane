import { Tooltip, TooltipProvider } from "@/components/ui/tooltip";
import { useT } from "@/i18n";
import { formatDay, formatExactIn, formatRelativeDay, formatRelativeIn } from "@/lib/datetime";
import { cn } from "@/lib/utils";

/** The dotted underline that says "hover or focus me for the exact time", and the focus ring of the panel. */
const HINT = "cursor-help rounded-sm underline decoration-dotted decoration-gray-400 underline-offset-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring";

/**
 * An instant as relative text ("5 min ago", "in 2 h") with the exact Cairo time ("7 Dec 2026, 14:55 Cairo time") in a
 * tooltip that opens on hover and on keyboard focus (the element is in the tab order). `now` is the server's clock
 * when the answer carries one. Shows `empty` (default "never") for no value.
 */
export function RelativeTime({ value, now, empty = "never", className }: {
  value: string | null | undefined;
  now: string | Date;
  empty?: string;
  className?: string;
}) {
  const { language } = useT();
  if (!value) return <span className={className}>{language === "ar" && empty === "never" ? "أبدًا" : empty}</span>;
  const exact = formatExactIn(value, language);
  if (exact === "—") return <span className={className}>—</span>;
  return (
    <TooltipProvider delayDuration={150}>
      <Tooltip content={language === "ar" ? `${exact} بتوقيت القاهرة` : `${exact} Cairo time`}>
        <time dateTime={value} dir={language === "ar" ? "rtl" : undefined} tabIndex={0} className={cn(HINT, className)}>{formatRelativeIn(value, now, language)}</time>
      </Tooltip>
    </TooltipProvider>
  );
}

/** A calendar day (YYYY-MM-DD) as relative text ("in 13 days", "yesterday") with the exact day ("20 Dec 2026") on hover and focus. */
export function RelativeDay({ value, today, empty = "—", className }: {
  value: string | null | undefined;
  today?: string;
  empty?: string;
  className?: string;
}) {
  if (!value) return <span className={className}>{empty}</span>;
  const exact = formatDay(value);
  if (exact === "—") return <span className={className}>—</span>;
  return (
    <TooltipProvider delayDuration={150}>
      <Tooltip content={exact}>
        <time dateTime={value} tabIndex={0} className={cn(HINT, className)}>{formatRelativeDay(value, today)}</time>
      </Tooltip>
    </TooltipProvider>
  );
}
