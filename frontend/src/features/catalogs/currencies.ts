import { useGetCurrenciesQuery } from "./catalogsApi";

/** Offered until the list is read, and by a server that does not keep it yet. */
const COMPANY = ["EGP", "USD", "EUR", "SAR", "AED", "GBP"];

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

/**
 * The company's one list of currencies (Settings, Catalogs), for every form that offers one: the shown ones, and the
 * record's own even when it is hidden or not in the list. `preselect` is for a new record only, and may change when the
 * list arrives: a form keeps the one it showed as soon as an amount is typed.
 */
export function useCurrencies(...recorded: (string | null | undefined)[]): { codes: string[]; preselect: string } {
  const listed = useGetCurrenciesQuery().currentData;
  const shown = listed?.filter((entry) => entry.is_active);
  const codes = shown?.length ? shown.map((entry) => entry.name) : COMPANY;
  return {
    codes: [...new Set([...codes, ...recorded.filter((code): code is string => !!code)])],
    preselect: shown?.find((entry) => entry.is_default)?.name ?? codes[0]!,
  };
}
