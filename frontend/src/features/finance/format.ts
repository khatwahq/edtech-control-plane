/**
 * Finance's numbers in words and back (design/finance.md §9.5): amounts are whole minor units and rates whole basis
 * points (a basis point is a hundredth of a percent), turned into text and parsed back with string and integer steps only, never a float. No rate,
 * fee or band has a default here: an empty field is sent as not set (null), as the API stores it (§3.3).
 */

// The currencies whose minor unit is not the hundredth (backend finance/server_costs.py ZERO_DECIMALS, THREE_DECIMALS).
const ZERO_DECIMALS = new Set(["BIF", "CLP", "DJF", "GNF", "ISK", "JPY", "KMF", "KRW", "PYG", "RWF", "UGX", "UYI", "VND", "VUV", "XAF", "XOF", "XPF"]);
const THREE_DECIMALS = new Set(["BHD", "IQD", "JOD", "KWD", "LYD", "OMR", "TND"]);

/** The decimals of `currency`'s minor unit. */
export function exponent(currency: string): number {
  if (ZERO_DECIMALS.has(currency)) return 0;
  if (THREE_DECIMALS.has(currency)) return 3;
  return 2;
}

export const CURRENCY_RE = /^[A-Z]{3}$/;
const MAX_MINOR = 10 ** 13; // the API's bound on an amount (finance/serializers.py MAX_MINOR)
const MAX_BP = 10_000; // 100 %: a bound, never a rate

function grouped(digits: string): string {
  return digits.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
}

/** "EGP 1,500.00" from 150000 minor units; "—" when not set. */
export function formatMinor(minor: number | null | undefined, currency: string | null | undefined): string {
  if (minor === null || minor === undefined) return "—";
  const places = currency ? exponent(currency) : 2;
  const digits = String(Math.abs(minor)).padStart(places + 1, "0");
  const whole = digits.slice(0, digits.length - places);
  const fraction = places ? `.${digits.slice(digits.length - places)}` : "";
  return `${currency ?? ""} ${minor < 0 ? "-" : ""}${grouped(whole)}${fraction}`.trim();
}

/** A chart axis label: ``formatMinor`` without an all-zero fraction ("EGP 18,000", but "EUR 2.50"). */
export function formatAxis(minor: number, currency: string): string {
  return formatMinor(minor, currency).replace(/\.0+$/, "");
}

/**
 * A typed number without its thousands commas ("1,500.50" is "1500.50"); null when a comma stands anywhere else. "48,50"
 * is how many people write 48.50, so dropping that comma would make it a hundred times larger.
 */
export function withoutGroups(text: string): string | null {
  const value = text.trim();
  if (!value.includes(",")) return value;
  return /^[1-9]\d{0,2}(,\d{3})+(\.\d+)?$/.test(value) ? value.replace(/,/g, "") : null;
}

/** An amount typed in the currency's main unit ("1500", "1500.5", "1,500.50"), as whole minor units. */
export function parseAmount(text: string, currency: string): { minor: number | null; error?: string } {
  const value = withoutGroups(text);
  if (value === "") return { minor: null };
  const places = exponent(currency);
  const match = /^(\d+)(?:\.(\d+))?$/.exec(value ?? "");
  if (!match) return { minor: null, error: "Write an amount in digits, with a dot before any decimals." };
  const fraction = match[2] ?? "";
  if (fraction.length > places) {
    return { minor: null, error: places ? `${currency} has ${places} decimal places at most.` : `${currency} has no decimal places.` };
  }
  const minor = Number(`${match[1]}${fraction.padEnd(places, "0")}`);
  if (!Number.isSafeInteger(minor) || minor > MAX_MINOR) return { minor: null, error: "This amount is too large." };
  return { minor };
}

/**
 * A decimal amount as an API string ("21.00", the fleet's monthly cost) in whole minor units, by string steps only
 * (never a float); trailing zeros past the currency's places are dropped. Null when the text is not such an amount.
 */
export function decimalMinor(text: string, currency: string): number | null {
  const match = /^(\d+)(?:\.(\d+))?$/.exec(text.trim());
  if (!match) return null;
  const places = exponent(currency);
  const fraction = (match[2] ?? "").replace(/0+$/, "");
  if (fraction.length > places) return null;
  const minor = Number(`${match[1]}${fraction.padEnd(places, "0")}`);
  return Number.isSafeInteger(minor) ? minor : null;
}

/** The text an amount field starts with for a stored amount ("" when not set). */
export function amountText(minor: number | null | undefined, currency: string): string {
  if (minor === null || minor === undefined) return "";
  return formatMinor(minor, currency).replace(/^[A-Z]{3} /, "").replace(/,/g, "");
}

/** "7.5 %" from 750 basis points; "—" when not set. */
export function formatRate(bp: number | null | undefined): string {
  if (bp === null || bp === undefined) return "—";
  return `${rateText(bp)} %`;
}

/** The text a rate field starts with for a stored rate ("7.5" for 750 bp; "" when not set). */
export function rateText(bp: number | null | undefined): string {
  if (bp === null || bp === undefined) return "";
  const whole = Math.trunc(bp / 100);
  const rest = String(bp % 100).padStart(2, "0").replace(/0+$/, "");
  return rest ? `${whole}.${rest}` : String(whole);
}

/** A percentage typed with at most two decimals ("7.5"), as whole basis points (750). */
export function parseRate(text: string): { bp: number | null; error?: string } {
  const value = text.trim().replace(/\s*%$/, "");
  if (!value) return { bp: null };
  const match = /^(\d{1,3})(?:\.(\d{1,2}))?$/.exec(value);
  if (!match) return { bp: null, error: "Write a percentage in digits, with at most two decimals." };
  const bp = Number(match[1]) * 100 + Number((match[2] ?? "").padEnd(2, "0"));
  if (bp > MAX_BP) return { bp: null, error: "A rate is at most 100 %." };
  return { bp };
}

/** A whole number of students or days typed in a field; null when empty, NaN when not a whole number. */
export function parseWhole(text: string): number | null {
  const value = text.trim();
  if (!value) return null;
  return /^\d{1,9}$/.test(value) ? Number(value) : Number.NaN;
}

/** A sentence with its `{name}` places filled in; `wrap` can set each value apart from the text around it. `{n:one:few}` counts in Arabic. */
export const fillText = (text: string, values: Record<string, string | number> = {}, wrap = (value: string) => value) =>
  text.replace(/\{(\w+)(?::([^:}]+):([^}]+))?\}/g, (place, name: string, one?: string, few?: string) => {
    if (!Object.hasOwn(values, name)) return place;
    const value = values[name]!;
    return one ? `${value} ${Number(value) >= 3 && Number(value) <= 10 ? few : one}` : wrap(String(value));
  });

/** English as it is written: the words of `termsLine` for a page that is not translated. */
const PLAIN = { tx: (en: string, values?: Record<string, string | number>) => fillText(en, values), money: formatMinor, rate: formatRate };

/** The commission models (backend finance/models.py CommissionTerms.Model), in the words of design/finance.md §11.1. */
export const MODEL_TEXT: Record<string, string> = {
  student_band: "Student bands",
  flat: "Flat monthly fee",
  hybrid: "Minimum or percent",
  percent: "Percent of sales",
  per_order: "Fixed amount per order",
  tiered: "Tiered (retired)",
};

/**
 * The models the Settings' default can take, in the owner's order; tiered is retired (commission_model_retired). per_order
 * is never a default (per_order_not_default): only a contract's own terms offer it.
 */
export const NEW_MODELS = ["student_band", "flat", "hybrid", "percent"] as const;
export const CONTRACT_MODELS = [...NEW_MODELS, "per_order"] as const;

/** What each model takes, in words (a hint under the model). */
export const MODEL_HINT: Record<string, string> = {
  student_band: "The month's paid orders times the rate of the band the client's student count falls in.",
  flat: "A fixed fee each month, whatever the sales.",
  hybrid: "The larger of the minimum and the month's paid orders times the rate.",
  percent: "The month's paid orders times the rate.",
  per_order: "A fixed amount for each paid order, in place of a percentage.",
  tiered: "Retired: kept readable for old contracts; new terms cannot use it.",
};

/** The student count a band is chosen by (backend FinanceSettings.CountSource); FQ14 is open, so it may be unset. */
export const COUNT_SOURCE_TEXT: Record<string, string> = {
  active_30d: "Active students (30 days)",
  students_total: "Total students",
};

export const BILLING_PERIOD_TEXT: Record<string, string> = { month: "Monthly" };

/** The minimum's name for a model: the flat model's minimum is its monthly fee. */
export function minimumLabel(model: string): string {
  return model === "flat" ? "Monthly fee" : "Minimum per month";
}

/** Which numbers a model uses (design/finance.md §11.1). */
export function modelUses(model: string): { rate: boolean; minimum: boolean; bands: boolean; perOrder: boolean } {
  return {
    rate: model === "percent" || model === "hybrid" || model === "student_band",
    minimum: model === "flat" || model === "hybrid",
    bands: model === "student_band",
    // its minimum and cap are optional limits on the month, not numbers it needs
    perOrder: model === "per_order",
  };
}

/** Commission terms in one line for a table cell: the model and the numbers it uses, in the words of `text` (./text.ts). */
export function termsLine(terms: { model: string; rate_bp: number | null; minimum_minor: number | null; bands: unknown[] | null; per_order_minor?: number | null } | null, currency: string, { tx, money, rate } = PLAIN): string {
  if (!terms) return tx("No commission terms");
  const uses = modelUses(terms.model);
  const parts = [tx(MODEL_TEXT[terms.model] ?? terms.model)];
  if (uses.bands) parts.push(!terms.bands?.length ? tx("no bands") : terms.bands.length === 1 ? tx("1 band") : tx("{n} bands", { n: terms.bands.length }));
  if (uses.rate && terms.model !== "student_band") parts.push(terms.rate_bp === null ? tx("rate not set") : rate(terms.rate_bp));
  if (uses.perOrder) parts.push(terms.per_order_minor == null ? tx("amount not set") : money(terms.per_order_minor, currency));
  if (uses.minimum || (uses.perOrder && terms.minimum_minor !== null)) {
    const label = tx(minimumLabel(terms.model)).toLowerCase();
    parts.push(terms.minimum_minor === null ? tx("{label} not set", { label }) : `${label} ${money(terms.minimum_minor, currency)}`);
  }
  return parts.join(" · ");
}

/** "sha256:21fe31df…" → "21fe31dfa154": enough to tell two keys or two payloads apart on screen. */
export function short(value: string): string {
  return value.replace(/^sha256:/, "").slice(0, 12);
}

/** (FQ12) Integer minor units with an explicit exponent, no currency label, by string arithmetic (never a float): 31337, 2 → "313.37". */
export function formatMinorUnits(minor: number, exponent: number): string {
  const negative = minor < 0;
  const digits = String(Math.abs(minor)).padStart(exponent + 1, "0");
  const whole = exponent ? digits.slice(0, -exponent) : digits;
  const grouped = whole.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  return `${negative ? "-" : ""}${grouped}${exponent ? `.${digits.slice(-exponent)}` : ""}`;
}
