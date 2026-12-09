/** "sha256:21fe31df…" → "21fe31dfa154": enough to tell two keys or two payloads apart on screen. */
export function short(value: string): string {
  return value.replace(/^sha256:/, "").slice(0, 12);
}

/** Integer minor units as a decimal amount, by string arithmetic (never a float): 31337, 2 → "313.37". */
export function formatMinor(minor: number, exponent: number): string {
  const negative = minor < 0;
  const digits = String(Math.abs(minor)).padStart(exponent + 1, "0");
  const whole = exponent ? digits.slice(0, -exponent) : digits;
  const grouped = whole.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  return `${negative ? "-" : ""}${grouped}${exponent ? `.${digits.slice(-exponent)}` : ""}`;
}
