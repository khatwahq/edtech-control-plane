import { type PlanVersion } from "@/features/finance/financeApi";
import { formatAxis, rateText } from "@/features/finance/format";

/** An amount in words for a sub line: "EGP 30,000", and in Arabic "30,000 ج.م" like the big amounts. */
export function amountLabel(minor: number, currency: string, language: "en" | "ar"): string {
  const text = formatAxis(minor, currency);
  return language === "ar" && currency === "EGP" ? `${text.replace(/^EGP /, "")} ج.م` : text;
}

/** The contract version in force. Null: none (or not loaded). */
export function inForce(results: PlanVersion[] | undefined): PlanVersion | null {
  return results?.find((version) => version.in_force) ?? null;
}

/** The commission as short text: "5%", "4.5–7%" over bands, a flat model's monthly fee; null when hidden or unset. */
export function shareText(version: PlanVersion, language: "en" | "ar"): string | null {
  const terms = version.commission_terms;
  if (!terms) return null;
  if (terms.model === "flat") return terms.minimum_minor == null ? null : amountLabel(terms.minimum_minor, terms.currency || version.currency, language);
  const rates = terms.model === "student_band" ? (terms.bands ?? []).flatMap((band) => (band.rate_bp === null ? [] : [band.rate_bp])) : terms.rate_bp == null ? [] : [terms.rate_bp];
  if (rates.length === 0) return null;
  const low = Math.min(...rates);
  const high = Math.max(...rates);
  return low === high ? `${rateText(low)}%` : `${rateText(low)}–${rateText(high)}%`;
}

