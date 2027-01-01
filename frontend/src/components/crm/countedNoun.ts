/** What a table's footer counts, in Arabic: the word after 1 and after 11 or more, the one word for two, and the one after 3 to 10. */
const AR: Record<string, [string, string, string]> = {
  clients: ["عميل", "عميلين", "عملاء"], alerts: ["تنبيه", "تنبيهين", "تنبيهات"], leads: ["عميل محتمل", "عميلين محتملين", "عملاء محتملين"],
  packages: ["باقة", "باقتين", "باقات"], releases: ["إصدار", "إصدارين", "إصدارات"], requests: ["طلب", "طلبين", "طلبات"], files: ["ملف", "ملفين", "ملفات"],
  servers: ["سيرفر", "سيرفرين", "سيرفرات"], deployments: ["عملية نشر", "عمليتين نشر", "عمليات نشر"],
};
const RULE = new Intl.PluralRules("ar");

/** A count in Arabic ("13 تنبيه", "3 تنبيهات"); two has its own word and no number ("تنبيهين"). Undefined for a noun not listed. */
export function countedAr(noun: string, count: number): string | undefined {
  const words = AR[noun];
  const rule = RULE.select(count);
  return words && (rule === "two" ? words[1] : `${count} ${words[rule === "few" ? 2 : 0]}`);
}
