import { exponent } from "./format";

/** The currency every stored rate is to: what one unit of the other one was worth in it. */
export const HOME = "EGP";

/** The typed exchange rate as the plain decimal string the API takes (commas dropped); null when it is not a number above zero. */
export function rateString(text: string): string | null {
  const value = text.trim().replace(/,/g, "");
  return /^\d{1,10}(\.\d{1,10})?$/.test(value) && Number(value) > 0 ? value : null;
}

/** An entered rate as a person writes it: no zeros after its last digit ("48.5000000000" is "48.5"). */
export const plainRate = (rate: string) => (rate.includes(".") ? rate.replace(/\.?0+$/, "") : rate);

/** What the amount is worth in EGP minor units, worked out in whole numbers and rounded once, half up, as the server does (backend finance/payment_fx.py). A preview only: the server's own figure is the one stored rows show. */
export function worthInEgp(minor: number, currency: string, rate: string): number {
  const [whole, fraction = ""] = rate.split(".");
  const numerator = BigInt(minor) * BigInt(whole! + fraction) * 10n ** BigInt(Math.max(0, exponent(HOME) - exponent(currency)));
  const denominator = 10n ** BigInt(fraction.length + Math.max(0, exponent(currency) - exponent(HOME)));
  return Number((numerator * 2n + denominator) / (denominator * 2n));
}
