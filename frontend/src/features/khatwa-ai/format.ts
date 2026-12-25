import { withoutGroups } from "@/features/finance/format";

export const MICRO = 1_000_000;
const MS_PER_MINUTE = 60_000;
const grouped = (n: number) => String(n).replace(/\B(?=(\d{3})+(?!\d))/g, ",");

/** Whole minutes of a duration, rounded down: a client is never shown minutes it does not have. */
export function minutes(ms: number): string {
  return grouped(Math.floor(ms / MS_PER_MINUTE));
}

/** How much of the pool is used, in whole percent; null when either is unknown or there is no pool. */
export function usedPercent(used: number | null, limit: number | null): number | null {
  return used === null || !limit ? null : Math.round((used / limit) * 100);
}

/**
 * An amount in millionths as digits without its currency: whole amounts as "400", others to the cent ("12.35"), rounded
 * half up. `places` keeps more (a cost per assessment is a fraction of a cent).
 */
export function amountDigits(micro: number, places = 2): string {
  const step = 10 ** (6 - places);
  const units = Math.round(Math.abs(micro) / step);
  const scale = 10 ** places;
  const fraction = units % scale;
  const text = grouped(Math.floor(units / scale)) + (fraction ? `.${String(fraction).padStart(places, "0")}` : "");
  return micro < 0 && units ? `−${text}` : text;
}

/** Typed minutes ("2,500") as a number; null unless they are whole and above zero. */
export function parseMinutes(text: string): number | null {
  const digits = withoutGroups(text) ?? "";
  return /^\d{1,8}$/.test(digits) && Number(digits) > 0 ? Number(digits) : null;
}

/** A typed amount ("75", "30.50") in millionths, by its digits and never through a float; null when it is not one. */
export function parseAmount(text: string): number | null {
  const match = /^(\d{1,9})(?:\.(\d{1,2}))?$/.exec(withoutGroups(text) ?? "");
  return match ? Number(match[1]) * MICRO + Number((match[2] ?? "").padEnd(2, "0")) * 10_000 : null;
}

const MONTHS_EN = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const MONTHS_AR = ["يناير", "فبراير", "مارس", "أبريل", "مايو", "يونيو", "يوليو", "أغسطس", "سبتمبر", "أكتوبر", "نوفمبر", "ديسمبر"];

/** "20 Dec" / "20 ديسمبر": the Cairo day of an instant (`cairoDay` is formatInstantDayShort's "20 Dec"). */
export function dayWords(cairoDay: string, language: "en" | "ar"): string {
  const [day, month] = cairoDay.split(" ");
  const index = MONTHS_EN.indexOf(month ?? "");
  return language === "ar" && index >= 0 ? `${day} ${MONTHS_AR[index]}` : cairoDay;
}
