import { useT } from "@/i18n";
import { formatDay, formatDayIn } from "@/lib/datetime";

/**
 * A date the server sent as YYYY-MM-DD, as "7 Mar 2027" (that calendar day, not shifted by any time zone), or
 * "7 مارس 2027" in Arabic, which keeps its own right-to-left order wherever it stands.
 */
export function Day({ value }: { value: string | null }) {
  const { language } = useT();
  if (!value || formatDay(value) === "—") return <>—</>;
  return <time dateTime={value} dir={language === "ar" ? "rtl" : undefined}>{formatDayIn(value, language)}</time>;
}
