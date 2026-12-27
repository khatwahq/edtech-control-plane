import { useT } from "@/i18n";
import { cairoDayOf, cairoToday, formatClock, formatInstantDayShortIn } from "@/lib/datetime";
import { useBoardText } from "@/pages/designV2/useBoardText";

/** "12 Dec · 16:40", with "Today" or "Yesterday" in place of the day where it is one. */
export function useWhen() {
  const { language } = useT();
  const tx = useBoardText();
  return (value: string | null) => {
    if (!value) return "—";
    const day = cairoDayOf(value), today = cairoToday(), yesterday = cairoToday(new Date(Date.now() - 86_400_000));
    return `${day === today ? tx("Today · section") : day === yesterday ? tx("Yesterday") : formatInstantDayShortIn(value, language)} · ${formatClock(value)}`;
  };
}
