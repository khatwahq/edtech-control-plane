/** Small text helpers for the CRM screens (no components here, so fast refresh keeps working). */

/** The initials of a name, for the sheet's avatar (as the Deal CRM's `avatar()`). */
export function initials(name: string): string {
  // "(Cairo)." gives its letter, not its bracket
  const words = name.split(/\s+/).map((word) => word.replace(/^[^\p{L}\p{N}]+/u, "")).filter(Boolean);
  return (words.length > 1 ? `${words[0]![0]}${words.at(-1)![0]}` : (words[0] ?? "?").slice(0, 2)).toUpperCase();
}

/** "HH:MM" from the API's "HH:MM:SS". */
export function shortTime(value: string | null | undefined): string {
  return value ? value.slice(0, 5) : "";
}

/** Arabic and Persian digits as 0-9, and without the marks that only set a text's direction: how a number is typed never hides it. */
function plainDigits(text: string): string {
  return text.normalize("NFKC").replace(/\p{Cf}/gu, "").replace(/[٠-٩۰-۹]/g, (digit) => String(digit.charCodeAt(0) & 0xf));
}

/**
 * The phone number or the email in a search, or null for plain words. Such a search goes through the POST lookup, never
 * the address: any "@"; any text made only of phone characters, however short (a partial number is refused by the
 * server, never put in the address); and a longer number written beside a name ("Ali 010..."), which is then looked up
 * by itself.
 */
export function contactIn(text: string): { phone: string } | { email: string } | null {
  const value = plainDigits(text).trim();
  if (value.includes("@")) return { email: value.split(/\s+/).find((word) => word.includes("@"))! };
  // whatever mark stands between the digits: a dash, a dot, the Arabic comma or thousands mark
  const number = /^[\d\s\p{P}\p{S}]*\d[\d\s\p{P}\p{S}]*$/u.exec(value) ?? /\+?\d(?:[\s\p{P}\p{S}]*\d){4,}/u.exec(value);
  return number && { phone: number[0].replace(/[^\d\s+()./-]/g, "").trim() };
}

/**
 * Whether the list may search while the text is still being typed. Never while it holds a digit (of any script), an "@"
 * or a dot: the text may be the start of a phone number or an email address, which must not reach the URL, the browser
 * history or a cache key. Such text is searched only on Enter (and then by POST if it holds a contact).
 */
export function maySearchAsYouType(text: string): boolean {
  return !/[\p{Nd}@.]/u.test(text.normalize("NFKC"));
}
