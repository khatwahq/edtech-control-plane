/**
 * A client's support WhatsApp group link: https, the host chat.whatsapp.com and the invite code (letters and digits, 20 to 24),
 * nothing else; the same rule as the server's (fleet/validators.py), which decides. A join credential for the group:
 * it is shown only as selectable text, never as a link, and never written to the URL, the console or browser storage.
 *
 * A paste is recognised as the server recognises it (normalise_support_whatsapp_url): spaces around it, WhatsApp's
 * "?mode=gi_t" (any query or fragment), a missing "https://", the scheme or host in capitals and one trailing "/" are
 * allowed. The form sends the paste (trimmed); the SERVER builds and stores the canonical link. Any other host, a user,
 * a port or another path is refused here and there.
 */
export const SUPPORT_LINK_MAX = 200; // the longest paste (the server's SUPPORT_WHATSAPP_PASTE_MAX_LENGTH)
export const SUPPORT_LINK_HINT = "Paste the support group's WhatsApp invite link (chat.whatsapp.com/…). Extras WhatsApp adds, like ?mode=gi_t, are removed. Leave empty for none.";

// The server's _SUPPORT_WHATSAPP_PASTE: an optional https scheme, the host, the code (its own case), one optional "/",
// then an optional query or fragment of printable ASCII (dropped).
const PASTE = /^(?:https:\/\/)?chat\.whatsapp\.com\/([A-Za-z0-9]{20,24})\/?(?:[?#][\x21-\x7e]*)?$/i;

/** The invite code of a recognised paste, or null. */
export function supportLinkCode(value: string): string | null {
  return PASTE.exec(value.trim())?.[1] ?? null;
}

/** The form's message for a typed value, or null when it is empty (none) or a recognised invite link. */
export function supportLinkError(value: string): string | null {
  if (!value.trim() || supportLinkCode(value)) return null;
  return "Only a WhatsApp group invite link: chat.whatsapp.com/ and the invite code. Another site, a user name or a port is not accepted.";
}

/** What the form says will be saved, for a recognised paste (the server stores it over https); null otherwise. */
export function supportLinkSavedAs(value: string): string | null {
  const code = supportLinkCode(value);
  return code ? `chat.whatsapp.com/${code}` : null;
}
