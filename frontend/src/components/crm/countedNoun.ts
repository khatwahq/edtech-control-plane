/** What a table's footer counts, in Arabic: the word after 1, 2 and 11 or more, and the one after 3 to 10. */
const AR: Record<string, [string, string]> = {
  clients: ["عميل", "عملاء"], alerts: ["تنبيه", "تنبيهات"], leads: ["عميل محتمل", "عملاء محتملين"], packages: ["باقة", "باقات"], releases: ["إصدار", "إصدارات"],
  requests: ["طلب", "طلبات"], files: ["ملف", "ملفات"], servers: ["سيرفر", "سيرفرات"], deployments: ["تركيبة", "تركيبات"],
};
const RULE = new Intl.PluralRules("ar");

/** The Arabic of a counted noun ("13 تنبيه", "3 تنبيهات"), without the number; undefined for a noun not listed. */
export function countedNounAr(noun: string, count: number): string | undefined {
  const words = AR[noun];
  return words && words[RULE.select(count) === "few" ? 1 : 0];
}
