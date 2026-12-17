import type { Language, MessageKey } from "@/i18n";
import type { PluralBase } from "@/i18n/core";

export type Translate = (key: MessageKey, params?: Record<string, string | number>) => string;
export type TranslateCount = (base: PluralBase, count: number, params?: Record<string, string | number>) => string;

/** "15 min", "3 h" or "5 days" (and the Arabic forms), from a span in milliseconds; never less than a minute. */
export function duration(tc: TranslateCount, ms: number): string {
  const minutes = Math.max(1, Math.floor(ms / 60_000));
  if (minutes < 60) return tc("today.dur.minute", minutes);
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return tc("today.dur.hour", hours);
  return tc("today.dur.day", Math.floor(hours / 24));
}

export const days = (tc: TranslateCount, count: number) => tc("today.dur.day", Math.max(1, count));

/** A sentence with `**key words**` in it, as the parts to draw: the plain text and the emphasised words. */
export function emphasised(text: string): { text: string; strong: boolean }[] {
  return text.split("**").map((part, index) => ({ text: part, strong: index % 2 === 1 })).filter((part) => part.text !== "");
}

export function greetingKey(hour: number): "today.greeting.morning" | "today.greeting.afternoon" | "today.greeting.evening" {
  return hour < 12 ? "today.greeting.morning" : hour < 18 ? "today.greeting.afternoon" : "today.greeting.evening";
}

/** A name or a server's words inside a sentence of the other direction: isolated, so Arabic punctuation does not jump around it. */
export function isolate(value: string, language: Language): string {
  return language === "ar" ? `\u2068${value}\u2069` : value;
}
