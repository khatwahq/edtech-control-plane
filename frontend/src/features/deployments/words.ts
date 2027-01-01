import type { Language } from "@/i18n/core";
import { cairoDayOf, formatClock, formatFeedTimeIn } from "@/lib/datetime";

const daysAgo = (value: string, now: Date) => Math.round((Date.parse(cairoDayOf(now.toISOString())) - Date.parse(cairoDayOf(value))) / 86_400_000);

/** The day of an instant for the figures: "Today", "Yesterday", "9 Dec". */
export function dayText(value: string, now: Date, language: Language): string {
  if (daysAgo(value, now) === 0) return language === "ar" ? "النهارده" : "Today";
  return formatFeedTimeIn(value, now, language);
}

/** When something was asked for: the hour too, for today and yesterday ("Yesterday 16:05", "9 Dec"). */
export function whenText(value: string, now: Date, language: Language): string {
  const ago = daysAgo(value, now);
  return ago === 0 || ago === 1 ? `${dayText(value, now, language)} ${formatClock(value)}` : dayText(value, now, language);
}
