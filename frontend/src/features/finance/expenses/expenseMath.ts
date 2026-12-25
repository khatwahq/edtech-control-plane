import { exponent, formatMinor } from "../format";
import type { Expense, ExpenseMoney } from "./expensesApi";

/** The company's own currency: the one the board shows every total in. */
export const HOME = "EGP";

/** The digits of an amount as the board writes them: "2,000" for pounds (no ".00"), "40.00" for any other currency. */
export function amountDigits(minor: number, currency: string, whole = currency === HOME): string {
  const text = formatMinor(Math.abs(minor), currency).replace(/^[A-Z]{3} /, "");
  const out = whole ? text.replace(/\.0+$/, "") : text;
  return minor < 0 ? `-${out}` : out;
}

const AR_UNIT: Record<string, string> = { EGP: "ج.م", USD: "دولار", EUR: "يورو", GBP: "جنيه إسترليني", SAR: "ريال", AED: "درهم" };

/** The word after the number in Arabic ("دولار", "يورو", "ج.م"); the code itself for a currency with no word. */
export const currencyWord = (currency: string, language: "en" | "ar") => (language === "ar" ? AR_UNIT[currency] ?? currency : currency);

/** +1 for an expense, -1 for the reversal row that cancels one (the report's own sign). */
const sign = (expense: Pick<Expense, "kind">) => (expense.kind === "reversal" ? -1 : 1);

/** A row that counts: neither reversed later nor itself a reversal. */
export const counts = (expense: Expense) => expense.kind === "expense" && !expense.reversed_by;

/** One total per currency, for amounts that cannot be added: [{currency, amount_minor}], largest first. */
export function perCurrency(rows: Expense[]): ExpenseMoney[] {
  const sums = new Map<string, number>();
  for (const row of rows) sums.set(row.currency, (sums.get(row.currency) ?? 0) + sign(row) * row.amount_minor);
  return [...sums.entries()].filter(([, amount]) => amount !== 0).sort((a, b) => b[1] - a[1]).map(([currency, amount_minor]) => ({ currency, amount_minor, exponent: exponent(currency) }));
}

/** The earlier period of the same length that ends the day before `from` (both Cairo days, YYYY-MM-DD). */
export function previousSpan(from: string, to: string): { from: string; to: string } {
  const day = (text: string) => Date.UTC(Number(text.slice(0, 4)), Number(text.slice(5, 7)) - 1, Number(text.slice(8, 10)));
  const text = (ms: number) => new Date(ms).toISOString().slice(0, 10);
  const span = day(to) - day(from);
  const end = day(from) - 86_400_000;
  return { from: text(end - span), to: text(end) };
}

/** Two letters for a name's avatar: the first letters of its first two words, else its first two letters. */
export function initials(name: string): string {
  // the board's avatars: the first two letters of the name ("Claude API" is CL, "Azure Speech" AZ)
  return name.trim().replace(/\s+/g, "").slice(0, 2).toUpperCase();
}

const pad = (n: number) => String(n).padStart(2, "0");
const parts = (day: string) => [Number(day.slice(0, 4)), Number(day.slice(5, 7)), Number(day.slice(8, 10))] as const;
const lastDay = (year: number, month: number) => new Date(Date.UTC(year, month, 0)).getUTCDate();

/** A day, `months` calendar months earlier; the 31st of a shorter month is its last day. */
function monthsBefore(day: string, months: number): string {
  const [year, month, date] = parts(day);
  const at = year * 12 + (month - 1) - months;
  const [y, m] = [Math.floor(at / 12), (at % 12) + 1];
  return `${y}-${pad(m)}-${pad(Math.min(date, lastDay(y, m)))}`;
}

/**
 * The period to compare a shown one with. This month and this year, still running: the same days of the month or the year
 * before. Whole calendar months (last month, or the same days picked by hand): as many whole months just before, so no day
 * is left out when the months differ in length. Any other span: the same number of days just before.
 */
export function comparisonSpan(name: string, from: string, to: string): { from: string; to: string } | null {
  if (name === "lifetime") return null;
  if (name === "this_month") return { from: monthsBefore(from, 1), to: monthsBefore(to, 1) };
  if (name === "this_year") return { from: monthsBefore(from, 12), to: monthsBefore(to, 12) };
  const [fromYear, fromMonth, fromDate] = parts(from);
  const [toYear, toMonth, toDate] = parts(to);
  if (fromDate === 1 && toDate === lastDay(toYear, toMonth)) {
    const months = (toYear - fromYear) * 12 + (toMonth - fromMonth) + 1;
    const [year, month] = parts(monthsBefore(`${toYear}-${pad(toMonth)}-01`, months));
    return { from: monthsBefore(from, months), to: `${year}-${pad(month)}-${pad(lastDay(year, month))}` };
  }
  return previousSpan(from, to);
}
