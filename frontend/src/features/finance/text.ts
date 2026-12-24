import { useMemo } from "react";

import { useT } from "@/i18n";
import { FINANCE_PAGE_AR } from "@/i18n/designBoardsFinancePage";
import { formatDayIn, formatMonthIn } from "@/lib/datetime";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { fillText, formatMinor, formatRate } from "./format";

/** The words, amounts and dates of a client's finance page in the panel's language. */
export interface FinanceText {
  /** The Arabic of an English sentence on the page, with its `{name}` places filled in. */
  tx: (en: string, values?: Record<string, string | number>) => string;
  /** "EGP 1,500.00", or "1,500.00 ج.م" in Arabic. */
  money: (minor: number | null | undefined, currency: string | null | undefined) => string;
  /** The currency on its own, in a label: "EGP", or "ج.م" in Arabic. */
  unit: (currency: string) => string;
  rate: (bp: number | null | undefined) => string;
  day: (value: string | null | undefined) => string;
  month: (value: string) => string;
}

// invisible marks that keep a run of text in its own direction inside a sentence of the other one
const LTR = "\u2066";
const RTL = "\u2067";
const AUTO = "\u2068";
const END = "\u2069";

const AR_UNIT: Record<string, string> = { EGP: "ج.م", USD: "دولار", EUR: "يورو", GBP: "جنيه إسترليني", SAR: "ريال", AED: "درهم" };

const ENGLISH: FinanceText = {
  tx: (en, values) => fillText(en, values),
  money: formatMinor,
  unit: (currency) => currency,
  rate: formatRate,
  day: (value) => formatDayIn(value, "en"),
  month: (value) => formatMonthIn(value, "en"),
};

function moneyAr(minor: number | null | undefined, currency: string | null | undefined): string {
  if (minor === null || minor === undefined) return "—";
  const digits = formatMinor(minor, currency).replace(/^[A-Z]{3} /, "");
  return `${RTL}${LTR}${digits}${END}${currency ? ` ${AR_UNIT[currency] ?? currency}` : ""}${END}`;
}

export function useFinanceText(): FinanceText {
  const { language } = useT();
  const board = useBoardText();
  return useMemo(() => {
    if (language !== "ar") return { ...ENGLISH, tx: (en, values) => fillText(board(en), values) };
    const words = (en: string) => {
      // parseAmount names the currency and its decimals in the sentence itself
      const places = /^([A-Z]{3}) has (?:(\d) decimal places at most|no decimal places)\.$/.exec(en);
      if (places) return places[2] ? `${places[1]} بتقبل ${places[2] === "2" ? "رقمين عشريين" : `${places[2]} أرقام عشرية`} بالكتير.` : `${places[1]} مالهاش أرقام عشرية.`;
      return Object.hasOwn(FINANCE_PAGE_AR, en) ? FINANCE_PAGE_AR[en]! : board(en);
    };
    return {
      tx: (en, values) => fillText(words(en), values, (value) => `${AUTO}${value}${END}`),
      money: moneyAr,
      unit: (currency) => AR_UNIT[currency] ?? currency,
      rate: (bp) => (bp === null || bp === undefined ? "—" : `${LTR}${formatRate(bp)}${END}`),
      day: (value) => formatDayIn(value, "ar"),
      month: (value) => formatMonthIn(value, "ar"),
    };
  }, [language, board]);
}
