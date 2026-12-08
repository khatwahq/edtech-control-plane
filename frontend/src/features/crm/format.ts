/** Small text helpers for the CRM screens (no components here, so fast refresh keeps working). */

/** The initials of a name, for the sheet's avatar (as the Deal CRM's `avatar()`). */
export function initials(name: string): string {
  const words = name.trim().split(/\s+/).filter(Boolean);
  return (words.length > 1 ? `${words[0]![0]}${words.at(-1)![0]}` : (words[0] ?? "?").slice(0, 2)).toUpperCase();
}

/** "HH:MM" from the API's "HH:MM:SS". */
export function shortTime(value: string | null | undefined): string {
  return value ? value.slice(0, 5) : "";
}

/** Looks like a phone number or an email address: such a search goes through the POST lookup, never the URL. */
export function looksLikeContact(text: string): boolean {
  const value = text.trim();
  if (value.includes("@")) return true;
  // any run of phone characters with a digit, however short: a partial number is looked up (and refused) by POST,
  // never put in the URL
  return /^[+\d\s().-]+$/.test(value) && /\d/.test(value);
}

/**
 * Whether the list may search while the text is still being typed. Never while it holds a digit, an "@" or a dot:
 * the text may be the start of a phone number or an email address, which must not reach the URL, the browser history
 * or a cache key. Such text is searched only on Enter (and then by POST if it looks like a contact).
 */
export function maySearchAsYouType(text: string): boolean {
  return !/[\d@.]/.test(text);
}
