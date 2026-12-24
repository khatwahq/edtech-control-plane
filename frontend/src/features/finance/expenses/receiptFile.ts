/** What the API takes (backend expenses/receipts.py): four types, 5 MB. */
export const RECEIPT_ACCEPT = ".pdf,.png,.jpg,.jpeg,.webp";
const MAX_BYTES = 5 * 1024 * 1024;

/** Why this file cannot be a receipt, before it is sent; null when it looks right. The API decides, by the bytes. */
export function receiptProblem(file: File): string | null {
  if (!/\.(pdf|png|jpe?g|webp)$/i.test(file.name)) return "Use a PDF, PNG, JPG or WebP file.";
  if (file.size === 0) return "This file is empty.";
  return file.size > MAX_BYTES ? "This file is too big. A receipt can be up to 5 MB." : null;
}

export function fileSize(bytes: number): string {
  return bytes < 1024 * 1024 ? `${Math.max(1, Math.round(bytes / 1024))} KB` : `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}
