import type { Band, CommissionTerms, DefaultTerms } from "./financeApi";
import { CURRENCY_RE, NEW_MODELS, amountText, modelUses, parseAmount, parseRate, parseWhole, rateText } from "./format";

export const MAX_BANDS = 10; // backend finance/models.py MAX_BANDS: a bound, not a rate

/** Commission terms as typed: every number is text, and an empty field is "not set" (sent as null, never a default). */
export interface TermsDraft {
  model: string;
  rate: string;
  minimum: string;
  bands: { from: string; rate: string }[];
  currency: string;
}

export function toTermsDraft(terms: Pick<DefaultTerms, "model" | "rate_bp" | "minimum_minor" | "bands" | "currency"> | null | undefined): TermsDraft {
  const currency = terms?.currency ?? "";
  return {
    model: terms?.model ?? "",
    rate: rateText(terms?.rate_bp),
    minimum: amountText(terms?.minimum_minor, currency),
    bands: (terms?.bands ?? []).map((band) => ({ from: String(band.from_students), rate: rateText(band.rate_bp) })),
    currency,
  };
}

export interface ReadTerms {
  model: Exclude<CommissionTerms["model"], "tiered">;
  rate_bp: number | null;
  minimum_minor: number | null;
  bands: Band[] | null;
}

/**
 * The draft as the API takes it: only the numbers the model uses (the others null), or the errors to show. `currency`
 * is the currency the minimum is in (the terms' own, or the version's).
 */
export function readTerms(draft: TermsDraft, currency: string): { terms?: ReadTerms; errors: Record<string, string> } {
  const errors: Record<string, string> = {};
  if (!(NEW_MODELS as readonly string[]).includes(draft.model)) return { errors: { model: "Choose a commission model." } };
  const uses = modelUses(draft.model);
  const rate = uses.rate ? parseRate(draft.rate) : { bp: null };
  if (rate.error) errors.rate = rate.error;
  let minimum: number | null = null;
  if (uses.minimum && draft.minimum.trim()) {
    if (!CURRENCY_RE.test(currency)) errors.minimum = "Give the currency first: the amount is in it.";
    else {
      const parsed = parseAmount(draft.minimum, currency);
      if (parsed.error) errors.minimum = parsed.error;
      minimum = parsed.minor;
    }
  }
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
  return { terms: { model: draft.model as ReadTerms["model"], rate_bp: rate.bp, minimum_minor: minimum, bands }, errors };
}
