import type { FilledText } from "@/pages/designV2/useBoardText";

import type { CrmActivityReport } from "../reportsApi";
import { counted, DAYS } from "../words";

type Language = "en" | "ar";
type Words = { en: [string, string]; ar: [string, string, string, string] };

export const CONTACTS: Words = { en: ["contact", "contacts"], ar: ["تواصل واحد", "تواصلين", "تواصل", "تواصل"] };
const MINUTES: Words = { en: ["minute", "minutes"], ar: ["دقيقة", "دقيقتين", "دقايق", "دقيقة"] };
const HOURS: Words = { en: ["hour", "hours"], ar: ["ساعة", "ساعتين", "ساعات", "ساعة"] };

/** A wait in the unit it is said in: minutes under an hour, hours up to two days, then days; at most one decimal. */
function measure(minutes: number): [number, Words] {
  if (minutes < 60) return [Math.round(minutes), MINUTES];
  if (minutes < 2 * 1440) return [Math.round(minutes / 6) / 10, HOURS];
  return [Math.round(minutes / 144) / 10, DAYS];
}

/** "3.5 hours", "ساعتين". */
export function waitText(minutes: number, language: Language): string {
  const [n, words] = measure(minutes);
  return Number.isInteger(n) ? counted(n, language, words) : `${n} ${language === "ar" ? words.ar[3] : words.en[1]}`;
}

/** The number and its unit apart, for a card: "3.5" and "hours". */
export function waitParts(minutes: number, language: Language): { n: string; unit: string } {
  const [n, words] = measure(minutes);
  return { n: String(n), unit: language === "ar" ? (n >= 3 && n <= 10 && Number.isInteger(n) ? words.ar[2] : words.ar[3]) : n === 1 ? words.en[0] : words.en[1] };
}

/** "6 pm", "6 م": an hour of the day. */
export function hourText(hour: number, language: Language): string {
  const half = hour < 12 ? { en: "am", ar: "ص" } : { en: "pm", ar: "م" };
  return `${hour % 12 || 12} ${half[language]}`;
}

/** A day of that weekday (0 is Monday, as the server counts), to be named by lib/datetime. 1 January 2024 was a Monday. */
export const dayOfWeekday = (weekday: number) => `2024-01-0${weekday + 1}`;

/** The team's week begins on Saturday. */
export const WEEK_ORDER = [5, 6, 0, 1, 2, 3, 4];

export const SPEED: Record<string, string> = { under_1h: "Within an hour", "1h_to_24h": "From an hour to a day", over_24h: "After a day" };
export const CONTACT_COUNTS: Record<string, string> = { "0": "0", "1_2": "1-2", "3_4": "3-4", "5_6": "5-6", "7_plus": "7+" };

const OUTCOME: Record<string, string> = {
  answered: "Answered · report", call_back_later: "Call back later", interested: "Interested", not_interested: "Not interested", wrong_number: "Wrong number", no_answer: "No answer or busy", busy: "No answer or busy",
};

/** How the calls ended: no answer and busy are one thing to the team. */
export function outcomes(rows: CrmActivityReport["outcomes"], fill: FilledText): { key: string; name: string; count: number }[] {
  const found = new Map<string, { key: string; name: string; count: number }>();
  for (const row of rows) {
    const key = row.outcome === "busy" ? "no_answer" : row.outcome;
    const held = found.get(key);
    found.set(key, { key, name: fill(OUTCOME[row.outcome] ?? row.outcome), count: (held?.count ?? 0) + row.count });
  }
  return [...found.values()].sort((a, b) => b.count - a.count);
}
