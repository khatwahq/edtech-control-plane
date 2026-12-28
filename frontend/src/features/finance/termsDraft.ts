import type { Band, CommissionTerms, DefaultTerms, VisibleTerms } from "./financeApi";
import { CURRENCY_RE, NEW_MODELS, amountText, modelUses, parseAmount, parseRate, parseWhole, rateText } from "./format";

export const MAX_BANDS = 10; // backend finance/models.py MAX_BANDS: a bound, not a rate

/** Commission terms as typed: every number is text, and an empty field is "not set" (sent as null, never a default). */
export interface TermsDraft {
  model: string;
  rate: string;
  minimum: string;
  /** The amount for each paid order, and the month's cap: only the per_order model. */
  perOrder: string;
  cap: string;
  bands: { from: string; rate: string }[];
  currency: string;
}

export function toTermsDraft(terms: Pick<DefaultTerms, "model" | "rate_bp" | "minimum_minor" | "bands" | "currency"> & Pick<VisibleTerms, "per_order_minor" | "cap_minor"> | null | undefined): TermsDraft {
  const currency = terms?.currency ?? "";
  return {
    model: terms?.model ?? "",
    rate: rateText(terms?.rate_bp),
    minimum: amountText(terms?.minimum_minor, currency),
    perOrder: amountText(terms?.per_order_minor, currency),
    cap: amountText(terms?.cap_minor, currency),
    bands: (terms?.bands ?? []).map((band) => ({ from: String(band.from_students), rate: rateText(band.rate_bp) })),
    currency,
  };
}

export interface ReadTerms {
  model: Exclude<CommissionTerms["model"], "tiered">;
  rate_bp: number | null;
  minimum_minor: number | null;
  bands: Band[] | null;
  per_order_minor?: number | null;
  cap_minor?: number | null;
}

/**
 * The draft as the API takes it: only the numbers the model uses (the others null), or the errors to show. `currency`
 * is the currency its amounts are in (the terms' own, or the version's); `models` are the ones that may be chosen here.
 */
export function readTerms(draft: TermsDraft, currency: string, models: readonly string[] = NEW_MODELS): { terms?: ReadTerms; errors: Record<string, string> } {
  const errors: Record<string, string> = {};
  if (!models.includes(draft.model)) return { errors: { model: "Choose a commission model." } };
  const uses = modelUses(draft.model);
  const rate = uses.rate ? parseRate(draft.rate) : { bp: null };
  if (rate.error) errors.rate = rate.error;
  const amount = (name: "minimum" | "perOrder" | "cap", used: boolean) => {
    if (!used || !draft[name].trim()) return null;
    if (!CURRENCY_RE.test(currency)) {
      errors[name] = "Give the currency first: the amount is in it.";
      return null;
    }
    const parsed = parseAmount(draft[name], currency);
    if (parsed.error) errors[name] = parsed.error;
    return parsed.minor;
  };
  const minimum = amount("minimum", uses.minimum || uses.perOrder);
  const perOrder = amount("perOrder", uses.perOrder);
  const cap = amount("cap", uses.perOrder);
  let bands: Band[] | null = null;
  if (uses.bands && draft.bands.length) {
    bands = [];
    for (const [index, band] of draft.bands.entries()) {
      const from = parseWhole(band.from);
      const bandRate = parseRate(band.rate);
      if (from === null || Number.isNaN(from) || from < 1) errors[`band-${index}`] = "Give the band's first student count as a whole number from 1.";
      else if (bandRate.error) errors[`band-${index}`] = bandRate.error;
      else bands.push({ from_students: from, rate_bp: bandRate.bp });
    }
  }
  if (Object.keys(errors).length) return { errors };
  const terms: ReadTerms = { model: draft.model as ReadTerms["model"], rate_bp: rate.bp, minimum_minor: minimum, bands };
  return { terms: uses.perOrder ? { ...terms, per_order_minor: perOrder, cap_minor: cap } : terms, errors };
}
