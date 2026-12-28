import type { Language } from "@/i18n/core";

/** "6 clients"; «عميل واحد», «عميلين», «6 عملاء», «11 عميل». */
export function clientsText(n: number, language: Language): string {
  if (language !== "ar") return `${n} ${n === 1 ? "client" : "clients"}`;
  if (n === 1) return "عميل واحد";
  if (n === 2) return "عميلين";
  return `${n} ${n % 100 >= 3 && n % 100 <= 10 ? "عملاء" : "عميل"}`;
}
