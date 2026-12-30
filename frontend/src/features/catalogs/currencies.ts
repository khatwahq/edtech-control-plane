import { useT } from "@/i18n";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { useGetCurrenciesQuery } from "./catalogsApi";

const WORDS: Record<string, string> = { EGP: "جنيه مصري", USD: "دولار", EUR: "يورو", SAR: "ريال سعودي", AED: "درهم إماراتي", GBP: "جنيه إسترليني" };
const NAMES = { ar: new Intl.DisplayNames("ar", { type: "currency" }), en: new Intl.DisplayNames("en", { type: "currency" }) };

/** "دولار (USD)" in Arabic; the code alone in English. */
export const currencyLabel = (code: string, language: "en" | "ar") =>
  language === "ar" ? `${WORDS[code] ?? NAMES.ar.of(code) ?? code} (\u2066${code}\u2069)` : code;

/** "Kenyan Shilling (KES)": a currency named in full, where one is looked for among all of them. */
export const currencyFullLabel = (code: string, language: "en" | "ar") =>
  language === "ar" ? currencyLabel(code, "ar") : `${NAMES.en.of(code) ?? code} (${code})`;

/** The codes the API accepts (backend catalogs/currencies.py TWO_DECIMALS): two decimals, as the panel writes every amount. */
const ADDABLE = (
  "AED AFN ALL AMD AOA ARS AUD AWG AZN BAM BBD BDT BMD BND BOB BRL BSD BTN BWP BYN BZD CAD CDF CHF CNY COP CRC CUP " +
  "CVE CZK DKK DOP DZD EGP ERN ETB EUR FJD FKP GBP GEL GHS GIP GMD GTQ GYD HKD HNL HTG HUF IDR ILS INR IRR JMD KES " +
  "KGS KHR KPW KYD KZT LAK LBP LKR LRD LSL MAD MDL MGA MKD MMK MNT MOP MRU MUR MVR MWK MXN MYR MZN NAD NGN NIO NOK " +
  "NPR NZD PAB PEN PGK PHP PKR PLN QAR RON RSD RUB SAR SBD SCR SDG SEK SGD SHP SLE SOS SRD SSP STN SVC SYP SZL THB " +
  "TJS TMT TOP TRY TTD TWD TZS UAH USD UYU UZS VED VES WST XCD XCG YER ZAR ZMW ZWG "
).trim().split(" ");

/** What Settings can still add: every accepted currency that is not in the list, hidden ones included. */
export const addableCurrencies = (listed: string[]) => ADDABLE.filter((code) => !listed.includes(code));

type Code = string | null | undefined;

export interface CurrencyChoices {
  options: { value: string; label: string }[];
  /** The code itself when it is among the options, else "": what a form may start on. */
  offered: (code: Code) => string;
  /** What a new record starts on: the list's default, or its only currency; "" until the list is read, and when it has none. */
  preselect: string;
  loading: boolean;
  /** Set when the list could not be read: a form says so and offers `retry`. */
  error: unknown;
  retry: () => void;
}

/**
 * The company's one list of currencies (Settings, Catalogs), for every form that offers one: the shown ones, then the
 * record's `own` that the list hides or no longer has, marked so. The list is never guessed: while it is not read, only
 * `own` is offered. A form keeps the currency it showed as soon as an amount is typed: the default may change after that.
 */
export function useCurrencies(...own: Code[]): CurrencyChoices {
  const { language } = useT();
  const tx = useBoardText();
  const { currentData: listed, error, refetch } = useGetCurrenciesQuery();
  const active = listed?.filter((entry) => entry.is_active) ?? [];
  const codes = active.map((entry) => entry.name);
  const others = [...new Set(own)].filter((code): code is string => !!code && !codes.includes(code));
  return {
    options: [
      ...codes.map((code) => ({ value: code, label: currencyLabel(code, language) })),
      ...others.map((code) => ({ value: code, label: listed ? `${currencyLabel(code, language)} · ${tx("Hidden · state")}` : currencyLabel(code, language) })),
    ],
    offered: (code) => (code && [...codes, ...others].includes(code) ? code : ""),
    preselect: active.find((entry) => entry.is_default)?.name ?? (codes.length === 1 ? codes[0]! : ""),
    loading: !listed && !error,
    error: listed ? undefined : error,
    retry: () => void refetch(),
  };
}
