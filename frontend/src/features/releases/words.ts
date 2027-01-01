import type { Language } from "@/i18n/core";
import { cairoDayOf, cairoToday, formatInstantDayIn, formatInstantDayShortIn } from "@/lib/datetime";

/** The day a release came out: "19 Dec", with its year when that is not this one. */
export function releasedText(value: string, language: Language): string {
  return cairoDayOf(value).slice(0, 4) === cairoToday().slice(0, 4) ? formatInstantDayShortIn(value, language) : formatInstantDayIn(value, language);
}

/** "6 clients"; «عميل واحد», «عميلين», «6 عملاء», «11 عميل». */
export function clientsText(n: number, language: Language): string {
  if (language !== "ar") return `${n} ${n === 1 ? "client" : "clients"}`;
  if (n === 1) return "عميل واحد";
  if (n === 2) return "عميلين";
  return `${n} ${n % 100 >= 3 && n % 100 <= 10 ? "عملاء" : "عميل"}`;
}
