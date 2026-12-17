/**
 * A client's support WhatsApp group link: https, the host chat.whatsapp.com and the invite code (letters and digits, 20 to 24),
 * nothing else; the same rule as the server's (fleet/validators.py), which decides. A join credential for the group:
 * it is shown only as selectable text, never as a link, and never written to the URL, the console or browser storage.
 *
 * A paste is cleaned first, as the server cleans it (normalise_support_whatsapp_url): spaces around it, WhatsApp's
 * "?mode=gi_t" (any query or fragment), a missing "https://", the scheme or host in capitals and one trailing "/" are
 * dropped, and the canonical link is what is saved. Any other host, a user, a port or another path is still refused.
 */
export const SUPPORT_LINK_PATTERN = /^https:\/\/chat\.whatsapp\.com\/[A-Za-z0-9]{20,24}$/;
/** The longest paste the field takes (the server's SUPPORT_WHATSAPP_PASTE_MAX_LENGTH); the saved link is at most 50. */
export const SUPPORT_LINK_MAX = 200;
export const SUPPORT_LINK_HINT = "Paste the support group's WhatsApp invite link (chat.whatsapp.com/…). Extras WhatsApp adds, like ?mode=gi_t, are removed. Leave empty for none.";

// The server's _SUPPORT_WHATSAPP_PASTE: an optional https scheme, the host, the code (its own case), one optional "/",
// then an optional query or fragment of printable ASCII (dropped).
const PASTE = /^(?:https:\/\/)?chat\.whatsapp\.com\/([A-Za-z0-9]{20,24})\/?(?:[?#][\x21-\x7e]*)?$/i;

/** The link as it will be saved: the canonical form of a recognised paste, else the trimmed value unchanged. */
export function normaliseSupportLink(value: string): string {
  const trimmed = value.trim();
  const found = PASTE.exec(trimmed);
  return found ? `https://chat.whatsapp.com/${found[1]}` : trimmed;
}

/** The form's message for a typed value, or null when it is empty (none) or valid once cleaned. */
export function supportLinkError(value: string): string | null {
  const cleaned = normaliseSupportLink(value);
  if (!cleaned || SUPPORT_LINK_PATTERN.test(cleaned)) return null;
  return "Only a WhatsApp group invite link: chat.whatsapp.com/ and the invite code. Another site, a user name or a port is not accepted.";
}

/** What the form says will be saved, for a valid paste; null when empty or invalid. */
export function supportLinkSavedAs(value: string): string | null {
  const cleaned = normaliseSupportLink(value);
  return cleaned && SUPPORT_LINK_PATTERN.test(cleaned) ? cleaned : null;
}
