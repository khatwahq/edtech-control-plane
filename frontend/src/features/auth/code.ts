export const CODE_LENGTH = 6;

/** The digits of what was typed or pasted, Arabic ones included ("٤٨١ ٩٠٢" is 481902): the server takes 0 to 9 only. */
export function codeDigits(text: string): string {
  return text.replace(/[٠-٩۰-۹]/g, (digit) => String(digit.charCodeAt(0) & 0xf)).replace(/\D/g, "").slice(0, CODE_LENGTH);
}
