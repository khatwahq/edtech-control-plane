import type { CSSProperties } from "react";

import { useMe } from "@/features/auth/useMe";
import { hasPermission } from "@/features/auth/permissions";
import { financeReaders, paymentReaders, revenueReaders } from "@/components/layout/navigation";
import { useId } from "react";

import { exponent } from "../format";
import { cairoToday, formatDayIn, formatDayShortIn } from "@/lib/datetime";
import type { PeriodParams } from "@/lib/period";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { HOME, amountDigits, currencyWord } from "./expenseMath";
import { type Billing, EXPENSE_VIEWERS, type ExpenseCategory, type Service } from "./expensesApi";
import { EXPENSES_PATH, PROFIT_PATH, VENDORS_PATH } from "./paths";

export type Choice = "last6" | "this_year" | "last_year" | "custom" | "lifetime";

/** The amount in pounds through the typed rate, as digits: "521.42" (by integer steps, rounded half up). */
export function poundsOf(minor: number, currency: string, rate: string): number | null {
  const match = /^(\d+)(?:\.(\d+))?$/.exec(rate);
  if (!match) return null;
  const fraction = match[2] ?? "";
  const numerator = BigInt(minor) * BigInt(match[1]! + fraction) * 10n ** BigInt(Math.max(0, exponent(HOME) - exponent(currency)));
  const denominator = 10n ** BigInt(fraction.length) * 10n ** BigInt(Math.max(0, exponent(currency) - exponent(HOME)));
  return Number((numerator * 2n + denominator) / (denominator * 2n));
}

/** "1 to 24 Dec 2026" / "من 1 لـ 24 ديسمبر 2026": the days the page covers, the first day's month left out when it is the same. */
export function rangeText(from: string, to: string, language: "en" | "ar", tx: (en: string) => string, withYear = true): string {
  if (!withYear) {
    const shortTo = formatDayShortIn(to, language);
    return tx("{a} to {b}").replace("{a}", from.slice(0, 7) === to.slice(0, 7) ? String(Number(from.slice(8, 10))) : formatDayShortIn(from, language)).replace("{b}", shortTo);
  }
  const sameMonth = from.slice(0, 7) === to.slice(0, 7);
  const start = sameMonth ? String(Number(from.slice(8, 10))) : formatDayShortIn(from, language) + (from.slice(0, 4) === to.slice(0, 4) ? "" : ` ${from.slice(0, 4)}`);
  return tx("{a} to {b}").replace("{a}", start).replace("{b}", formatDayIn(to, language));
}

/** A count and its noun in the board's words: "9 expenses"; in Arabic "مصروف واحد", "مصروفين", "9 مصروفات", "11 مصروف". */
export function expensesCount(n: number, language: "en" | "ar", tx: (en: string) => string): string {
  if (language !== "ar") return n === 1 ? "1 expense" : `${n} expenses`;
  if (n === 1) return "مصروف واحد";
  if (n === 2) return "مصروفين";
  return tx(n >= 3 && n <= 10 ? "{n} expenses · rule" : "{n} expenses").replace("{n}", String(n));
}

export const REASONS = ["Entered twice", "Wrong amount", "Wrong vendor", "Wrong date", "Another reason"] as const;

/** The plain text of an amount (a tooltip, a sentence). */
export function amountText(minor: number, currency: string, language: "en" | "ar", whole?: boolean): string {
  const digits = amountDigits(minor, currency, whole);
  return language === "ar" ? `${digits} ${currencyWord(currency, language)}` : `${currency} ${digits}`;
}

/** The category's name in the panel's language: a seeded one has an Arabic name, one a person added uses the one they typed. */
export function categoryName(category: Pick<ExpenseCategory, "name" | "name_ar">, language: "en" | "ar"): string {
  return language === "ar" && category.name_ar ? category.name_ar : category.name;
}

export const BILLING_TEXT: Record<Billing, string> = { subscription: "Subscription", prepaid: "Prepaid wallet", postpaid: "Postpaid card", yearly: "Yearly" };

/** A day of the month as the board writes it: "5th"; in Arabic "يوم 5". */
export function dayOfMonth(day: number, language: "en" | "ar"): string {
  if (language === "ar") return `يوم ${day}`;
  const suffix = day % 100 >= 11 && day % 100 <= 13 ? "th" : ({ 1: "st", 2: "nd", 3: "rd" } as Record<number, string>)[day % 10] ?? "th";
  return `${day}${suffix}`;
}

/** The services a cost can belong to, as the board names them. */
export function serviceName(service: Service, tx: (en: string) => string): string {
  return tx(service === "lms" ? "LMS" : service === "khatwa_ai" ? "Khatwa AI" : "VStream");
}

/** A table with an amount of a million or more widens its amount column (the board draws it for up to six digits). */
export function amountColumn(minors: number[]): CSSProperties | undefined {
  return minors.some((minor) => Math.abs(minor) >= 100_000_000) ? { "--amount": "140px" } as CSSProperties : undefined;
}

/** The pages of the Finance tab bar the person may open. */
export function useFinanceTabs() {
  const me = useMe();
  const tx = useBoardText();
  const finance = financeReaders.some((key) => hasPermission(me, key));
  const payments = paymentReaders.some((key) => hasPermission(me, key));
  const share = hasPermission(me, "finance.view"); // our share of the sales; the API also wants sales.view and business metrics
  const revenue = revenueReaders.every((key) => hasPermission(me, key));
  const expenses = EXPENSE_VIEWERS.some((key) => hasPermission(me, key));
  return [
    { id: "contracts", label: tx("Contracts"), to: "/finance/contracts", shown: finance },
    { id: "payments", label: tx("Payments · section"), to: "/finance/payments", shown: payments },
    { id: "invoices", label: tx("Invoices · section"), to: "/finance/invoices", shown: finance },
    { id: "revenue", label: tx("Revenue"), to: "/finance/revenue", shown: share || revenue },
    { id: "expenses", label: tx("Expenses"), to: EXPENSES_PATH, shown: expenses },
    { id: "vendors", label: tx("Vendors"), to: VENDORS_PATH, shown: expenses },
    { id: "profit", label: tx("Profit and loss"), to: PROFIT_PATH, shown: expenses && revenue },
  ].filter((tab) => tab.shown);
}

export function useFieldId() {
  return useId();
}

/** The query parameters of a choice (the API's periods, or a custom range for the two it has no name for). */
export function paramsOf(choice: Choice, custom: { from: string; to: string }, today = cairoToday()): PeriodParams | null {
  const year = Number(today.slice(0, 4));
  const month = Number(today.slice(5, 7));
  if (choice === "this_year") return { period: "this_year" };
  if (choice === "lifetime") return { period: "lifetime" };
  if (choice === "last_year") return { period: "custom", from: `${year - 1}-01-01`, to: `${year - 1}-12-31` };
  if (choice === "last6") {
    const start = month - 5 > 0 ? [year, month - 5] : [year - 1, month + 7];
    return { period: "custom", from: `${start[0]}-${pad(start[1]!)}-01`, to: today };
  }
  return custom.from && custom.to ? { period: "custom", ...custom } : null;
}

/** A nice top for an axis: the next of 1, 2, 3, 5, 8 or 10 times a power of ten. */
export function niceMax(value: number): number {
  if (value <= 0) return 1;
  const power = 10 ** Math.floor(Math.log10(value));
  for (const step of [1, 2, 3, 5, 8, 10]) if (step * power >= value) return step * power;
  return 10 * power;
}

const pad = (n: number) => String(n).padStart(2, "0");

/** "Reversed" of an expense (masculine, as its boards write it); the shared board text is a payment's, "اتلغت". */
export const REVERSED_AR = "اتلغى";

/** "43%", kept in one piece inside an Arabic sentence, where the sign would otherwise jump to the other side. */
export function percentText(value: number, language: "en" | "ar"): string {
  return language === "ar" ? `\u2066${value}%\u2069` : `${value}%`;
}
