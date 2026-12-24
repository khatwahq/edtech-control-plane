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

/** A decimal string ("58.00", "0.0172") as a scaled integer: value = n / 10^scale. null for text that is not one. */
function scaled(rate: string): { n: bigint; scale: number } | null {
  const match = /^(\d+)(?:\.(\d+))?$/.exec(rate);
  if (!match) return null;
  const fraction = match[2] ?? "";
  return { n: BigInt(match[1]! + fraction), scale: fraction.length };
}

/**
 * What an expense came to in `to`, in minor units, through the rate typed on it (`fx_rate` of `fx_currency` per unit of
 * `currency`), by integer steps only. null when there is no rate to `to` (the board then shows only the amount).
 */
export function converted(expense: Pick<Expense, "amount_minor" | "currency" | "fx_rate" | "fx_currency">, to = HOME): number | null {
  if (expense.currency === to) return expense.amount_minor;
  if (!expense.fx_rate || expense.fx_currency !== to) return null;
  const rate = scaled(expense.fx_rate);
  if (!rate) return null;
  const shift = exponent(to) - exponent(expense.currency);
  let numerator = BigInt(expense.amount_minor) * rate.n;
  let denominator = 10n ** BigInt(rate.scale);
  if (shift >= 0) numerator *= 10n ** BigInt(shift);
  else denominator *= 10n ** BigInt(-shift);
  return Number((numerator * 2n + denominator) / (denominator * 2n)); // rounded half up
}

/** +1 for an expense, -1 for the reversal row that cancels one (the report's own sign). */
export const sign = (expense: Pick<Expense, "kind">) => (expense.kind === "reversal" ? -1 : 1);

/** A row that counts: neither reversed later nor itself a reversal. */
export const counts = (expense: Expense) => expense.kind === "expense" && !expense.reversed_by;

/** The sum of `rows` in `to` (the signed amount of each), or null when any row has no rate to it. */
export function totalIn(rows: Expense[], to = HOME): number | null {
  let sum = 0;
  for (const row of rows) {
    const value = converted(row, to);
    if (value === null) return null;
    sum += sign(row) * value;
  }
  return sum;
}

/** What a recurring expense costs per month: a yearly one over twelve months, as the board says. */
export function perMonth(expense: Expense, to = HOME): number | null {
  const value = converted(expense, to);
  if (value === null || !expense.cycle) return null;
  return expense.cycle === "yearly" ? Math.round(value / 12) : value;
}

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

/** The period to compare a shown one with: the same days of the month before for this month, else the span just before. */
export function comparisonSpan(name: string, from: string, to: string): { from: string; to: string } | null {
  if (name === "lifetime") return null;
  if (name === "this_month") {
    const year = Number(from.slice(0, 4));
    const month = Number(from.slice(5, 7));
    const [py, pm] = month === 1 ? [year - 1, 12] : [year, month - 1];
    const last = new Date(Date.UTC(py, pm, 0)).getUTCDate();
    const pad = (n: number) => String(n).padStart(2, "0");
    return { from: `${py}-${pad(pm)}-01`, to: `${py}-${pad(pm)}-${pad(Math.min(Number(to.slice(8, 10)), last))}` };
  }
  return previousSpan(from, to);
}
