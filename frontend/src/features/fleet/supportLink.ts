/**
 * A client's support WhatsApp group link: https, the host chat.whatsapp.com and the invite code (letters and digits, 20 to 24),
 * nothing else; the same rule as the server's (fleet/validators.py), which decides. A join credential for the group:
 * it is shown only as selectable text, never as a link, and never written to the URL, the console or browser storage.
 */
export const SUPPORT_LINK_PATTERN = /^https:\/\/chat\.whatsapp\.com\/[A-Za-z0-9]{20,24}$/;
export const SUPPORT_LINK_MAX = 64;
export const SUPPORT_LINK_HINT = "A chat.whatsapp.com/… group invite link (https) only: the support group's invite link. Leave empty for none.";

/** The form's message for a typed value, or null when it is empty (none) or valid. Surrounding spaces are ignored. */
export function supportLinkError(value: string): string | null {
  const trimmed = value.trim();
  if (!trimmed || SUPPORT_LINK_PATTERN.test(trimmed)) return null;
  return "Only a WhatsApp group invite link: https, chat.whatsapp.com/ and the invite code, nothing else.";
}
