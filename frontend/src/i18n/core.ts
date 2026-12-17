import { ar } from "./ar";
import { en, type MessageKey } from "./en";

export type Language = "ar" | "en";
export type Theme = "light" | "dark";
export type { MessageKey };

export const LANGUAGES: readonly Language[] = ["en", "ar"];
export const THEMES: readonly Theme[] = ["light", "dark"];

const catalogues: Record<Language, Record<string, string>> = { en, ar };

export type Params = Record<string, string | number>;

/** Digits stay Western (0-9) in both languages, with a comma between thousands, as money and codes are written. */
export function formatNumber(value: number): string {
  return new Intl.NumberFormat("en-US", { useGrouping: true }).format(value);
}

/** The message in `language`, its {placeholders} filled from `params` (numbers as Western digits). */
export function translate(language: Language, key: MessageKey, params?: Params): string {
  const text = catalogues[language][key] ?? en[key];
  if (!params) return text;
  return text.replace(/\{(\w+)\}/g, (whole, name: string) => {
    const value = params[name];
    return value === undefined ? whole : typeof value === "number" ? formatNumber(value) : value;
  });
}

/** The message for a count, by the language's plural rule: `<base>.one`, `.two`, `.few`, `.many`, `.other`, `{count}` in it. */
export type PluralBase = Extract<MessageKey, `${string}.other`> extends `${infer Base}.other` ? Base : never;

export function translateCount(language: Language, base: PluralBase, count: number, params?: Params): string {
  const rule = new Intl.PluralRules(language).select(count);
  const exact = `${base}.${rule}`;
  const key = (exact in catalogues[language] ? exact : `${base}.other`) as MessageKey;
  return translate(language, key, { ...params, count });
}

/** `ar` when the browser's first language is Arabic, else `en`. The default until the user's own setting says otherwise. */
export function browserLanguage(): Language {
  const first = (typeof navigator === "undefined" ? "" : navigator.languages?.[0] ?? navigator.language ?? "").toLowerCase();
  return first === "ar" || first.startsWith("ar-") ? "ar" : "en";
}

export function directionOf(language: Language): "ltr" | "rtl" {
  return language === "ar" ? "rtl" : "ltr";
}
