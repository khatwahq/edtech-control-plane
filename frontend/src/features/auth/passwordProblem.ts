import type { Language, MessageKey } from "@/i18n";

/** The server's password rules (Django's four validators, and the field's own longest length) by their English sentence: the API sends no code for them. */
const RULES: [RegExp, MessageKey][] = [
  [/too short.*?(\d+)/, "auth.password.tooShort"],
  [/no more than (\d+)/, "auth.password.tooLong"],
  [/too common/, "auth.password.tooCommon"],
  [/entirely numeric/, "auth.password.onlyNumbers"],
  [/too similar/, "auth.password.tooSimilar"],
];

/**
 * Why a new password was refused, in the panel's language; a rule this list does not
 * know keeps the server's words, which are English, so in Arabic it says only that another password is needed.
 */
export function passwordProblem(messages: string[], t: (key: MessageKey, params?: Record<string, string | number>) => string, language: Language): string {
  const told = messages.map((message) => {
    for (const [rule, key] of RULES) {
      const found = rule.exec(message);
      if (found) return t(key, { count: found[1] ?? "" });
    }
    return language === "ar" ? t("auth.password.notAllowed") : message;
  });
  return [...new Set(told)].join(" ");
}
