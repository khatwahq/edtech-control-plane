import { formatDayIn, formatDayRange, formatMonthLongIn } from "@/lib/datetime";
import type { FilledText } from "@/pages/designV2/useBoardText";

import { currencyWord } from "@/features/finance/expenses/expenseMath";
import { formatMinor } from "@/features/finance/format";

import type { AskedClient, Left, Span, LibraryReport } from "./reportsApi";

type Language = "en" | "ar";

const days = (span: Span) => Math.round((Date.parse(`${span.to}T00:00:00Z`) - Date.parse(`${span.from}T00:00:00Z`)) / 86_400_000) + 1;

/** What a change is measured against, for the end of "▲ 24% …": "vs November", "عن نوفمبر". */
export function againstText(before: Span, language: Language, fill: FilledText): string {
  if (before.name === "this_month" || before.name === "last_month") return fill("vs {name}", { name: formatMonthLongIn(before.from.slice(0, 7), language) });
  if (before.name === "this_year") return fill("vs {name}", { name: before.from.slice(0, 4) });
  const count = days(before);
  return count === 1 ? fill("vs the day before") : fill("vs the {span} before", { span: counted(count, language, DAYS) });
}

/** The line under the filters: the days the page covers and what they are compared with. */
export function periodSentence(period: Span, before: Span | null, language: Language, fill: FilledText): string {
  const range = period.from === period.to ? formatDayIn(period.to, language) : formatDayRange(period.from, period.to, language);
  if (!before) return `${range}.`;
  const month = () => formatMonthLongIn(before.from.slice(0, 7), language);
  const count = days(before);
  const against = before.name === "this_month" ? fill("compared with the same days of {name}", { name: month() })
    : before.name === "last_month" ? fill("compared with {name}", { name: month() })
      : before.name === "this_year" ? fill("compared with the same days of {name}", { name: before.from.slice(0, 4) })
        : count === 1 ? fill("compared with the day before") : fill("compared with the {span} before", { span: counted(count, language, DAYS) });
  return `${range}${language === "ar" ? "، " : ", "}${against}.`;
}

/** Whole numbers with their thousands: "7,940"; a real minus. */
export function countText(value: number): string {
  const text = String(Math.abs(Math.round(value))).replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  return value < 0 && text !== "0" ? `−${text}` : text;
}

/** The digits of an amount, without its currency and without an all-zero fraction: "38,500", "4.85", "−2,850". */
export function digitsOf(minor: number, currency = "EGP"): string {
  const text = formatMinor(Math.abs(minor), currency).replace(/^[A-Z]{3} /, "").replace(/\.0+$/, "");
  return minor < 0 ? `−${text}` : text;
}

/** An amount inside a sentence: "EGP 2,850", "2,850 ج.م". */
export function moneyText(minor: number, language: Language, currency = "EGP"): string {
  return language === "ar" ? `${digitsOf(minor, currency)} ${currencyWord(currency, language)}` : `${currency} ${digitsOf(minor, currency)}`;
}

/** An amount with what has no exchange rate beside it. Pounds of zero are left out when something else came in. */
export function amountText(minor: number, left: Left[], language: Language): string {
  const others = left.map((one) => moneyText(one.amount_minor, language, one.currency));
  return [...(minor !== 0 || others.length === 0 ? [moneyText(minor, language)] : []), ...others].join(" + ");
}

/** Basis points as a percentage: "24%"; one decimal only under 1%, so a small change does not read as none. */
export function percentOf(bp: number): string {
  const value = Math.abs(bp) / 100;
  const text = value > 0 && value < 1 ? value.toFixed(1) : String(Math.round(value));
  return `${bp < 0 && Number(text) !== 0 ? "−" : ""}${text}%`;
}

/** What has no exchange rate, one entry per currency over several blocks: "USD 40 · EUR 12". */
export function leftOut(lists: Left[][]): Left[] {
  const found = new Map<string, Left>();
  for (const left of lists.flat()) {
    const held = found.get(left.currency);
    found.set(left.currency, held ? { ...held, amount_minor: held.amount_minor + left.amount_minor } : left);
  }
  return [...found.values()];
}

/** A count with its noun: English one/many, Arabic by the number (one, two, 3 to 10, 11 and more). */
export function counted(n: number, language: Language, words: { en: [string, string]; ar: [string, string, string, string] }): string {
  if (language !== "ar") return n === 1 ? `1 ${words.en[0]}` : `${countText(n)} ${words.en[1]}`;
  const [one, two, few, many] = words.ar;
  if (n === 1) return one;
  if (n === 2) return two;
  const rest = n % 100;
  return `${countText(n)} ${rest >= 3 && rest <= 10 ? few : many}`;
}
/** A number that stands for people or things already named: in Arabic one and two are words ("واحد", "اتنين"). */
export const numberWord = (n: number, language: Language): string => (language === "ar" && n === 1 ? "واحد" : language === "ar" && n === 2 ? "اتنين" : countText(n));
export const INVOICES = { en: ["invoice", "invoices"] as [string, string], ar: ["فاتورة واحدة", "فاتورتين", "فواتير", "فاتورة"] as [string, string, string, string] };
export const CLIENTS = { en: ["client", "clients"] as [string, string], ar: ["عميل واحد", "عميلين", "عملاء", "عميل"] as [string, string, string, string] };
export const STUDENTS = { en: ["student", "students"] as [string, string], ar: ["طالب واحد", "طالبين", "طلاب", "طالب"] as [string, string, string, string] };
export const MONTHS = { en: ["month", "months"] as [string, string], ar: ["شهر", "شهرين", "شهور", "شهر"] as [string, string, string, string] };
export const ATTEMPTS = { en: ["attempt", "attempts"] as [string, string], ar: ["محاولة واحدة", "محاولتين", "محاولات", "محاولة"] as [string, string, string, string] };
export const DAYS = { en: ["day", "days"] as [string, string], ar: ["يوم", "يومين", "أيام", "يوم"] as [string, string, string, string] };

/** The top of an axis of counts: round, and even, so that its middle is a whole number too. */
export function wholeTop(highest: number): number {
  for (let power = 1; ; power *= 10) {
    const top = [1, 1.2, 1.5, 2, 3, 4, 5, 6, 8].map((step) => Math.round(step * power * 10) / 10).find((one) => one >= highest && one % 2 === 0);
    if (top !== undefined) return top;
  }
}

/** The top of a chart's axis: the nearest round number over the highest value. */
export function axisTop(highest: number): number {
  if (highest <= 0) return 1;
  const power = 10 ** Math.floor(Math.log10(highest));
  const step = [1, 1.2, 1.5, 2, 2.5, 3, 4, 4.5, 5, 6, 8, 10].find((one) => one * power >= highest * 0.9999) ?? 10;
  return Number((step * power).toPrecision(6));
}

/** A tick of an axis whose top is `top`: "22.5k", "1.5m", "80". */
export function tickText(value: number, top: number): string {
  const [unit, size] = top >= 1_000_000 ? ["m", 1_000_000] as const : top >= 1000 ? ["k", 1000] as const : ["", 1] as const;
  return `${Number((value / size).toFixed(2))}${unit}`;
}
/** The day the platform's numbers of one client start on, as a sentence after where they come from. Money does not start on it, so never beside money alone. */
export const sinceText = (client: AskedClient | null | undefined, language: Language, fill: FilledText): string =>
  client?.counted_from ? ` ${fill("Its students and use are counted from {date}.", { date: formatDayIn(client.counted_from, language) })}` : "";
export const LEADS = { en: ["lead", "leads"] as [string, string], ar: ["عميل محتمل واحد", "عميلين محتملين", "عملاء محتملين", "عميل محتمل"] as [string, string, string, string] };
export const DEMOS = { en: ["demo", "demos"] as [string, string], ar: ["ديمو واحد", "2 ديمو", "ديمو", "ديمو"] as [string, string, string, string] };
export const SERVERS = { en: ["server", "servers"] as [string, string], ar: ["سيرفر واحد", "سيرفرين", "سيرفرات", "سيرفر"] as [string, string, string, string] };

/** A short amount for a chart: "102.0k", "1.2m", "850". */
export function shortText(value: number, places = 1): string {
  const size = Math.abs(value);
  const text = size >= 1_000_000 ? `${(size / 1_000_000).toFixed(places)}m` : size >= 1000 ? `${(size / 1000).toFixed(places)}k` : String(Math.round(size));
  return value < 0 && text !== "0" ? `−${text}` : text;
}

/** Where a page's student numbers come from, and who is missing from them. */
export function platformSource(found: { measured: number; clients: number; client: AskedClient | null }, language: Language, fill: FilledText): string {
  const silent = found.clients - found.measured;
  if (found.client && found.clients === 0) return "";
  if (found.client) return (silent > 0 ? fill("{name} sent no report, so its numbers show as “Not measured”.", { name: found.client.name }) : fill("Platform numbers: {name} only.", { name: found.client.name })) + sinceText(found.client, language, fill);
  return platformText(found, language, fill);
}

/** Which clients the platform's numbers are of, and how many of them sent no report. */
export function platformText({ clients: all, measured }: { clients: number; measured: number }, language: Language, fill: FilledText): string {
  const [silent, clients] = [all - measured, counted(all, language, CLIENTS)];
  if (silent === 0) return fill(all > 2 ? "Platform numbers from all {clients}." : "Platform numbers from {clients}.", { clients });
  return fill(silent === 1 ? "Platform numbers from {n} of {clients}. {silent} sent no report and shows as “Not measured”." : "Platform numbers from {n} of {clients}. {silent} sent no report and show as “Not measured”.",
    { n: numberWord(measured, language), clients, silent: numberWord(silent, language) });
}

/** Why a report cannot be exported now, or null when it can. */
export const whyNot = (row: LibraryReport): string | null => (!row.ready ? "This report has no numbers yet." : row.can_export ? null : "Your role cannot export this report.");
