import { useState } from "react";

import { useT } from "@/i18n";
import { useBoardText } from "@/pages/designV2/useBoardText";

import { LabeledSelect } from "./select-field";

/** The currencies the company works in, each with the word Arabic writes for it. */
const CURRENCY_NAMES: Record<string, string> = { EGP: "جنيه مصري", USD: "دولار", EUR: "يورو", SAR: "ريال سعودي", AED: "درهم إماراتي", GBP: "جنيه إسترليني" };

/**
 * A currency picked, never typed. A recorded code outside the list stays offered, also after another one is picked.
 * `none` is the empty choice's words.
 */
export function CurrencySelect({ value, onValueChange, label, hint, error, required, none }: {
  value: string; onValueChange: (code: string) => void; label: string; hint?: string; error?: string | null; required?: boolean; none?: string;
}) {
  const { language } = useT();
  const tx = useBoardText();
  const [recorded] = useState(value);
  const codes = [...new Set([...Object.keys(CURRENCY_NAMES), recorded, value])].filter(Boolean);
  return (
    <LabeledSelect label={label} hint={hint} error={error} required={required} value={value} onValueChange={onValueChange}
      options={[{ value: "", label: none ?? tx("Choose") }, ...codes.map((code) => ({ value: code, label: language === "ar" && CURRENCY_NAMES[code] ? `${CURRENCY_NAMES[code]} (\u2066${code}\u2069)` : code }))]} />
  );
}
