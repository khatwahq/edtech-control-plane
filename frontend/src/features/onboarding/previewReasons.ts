/**
 * Why the Brand step has no platform preview, in words for the person. The keys are the fixed codes the server sends
 * (`backend/releases/preview.py` CODES, plus `none` and `pending`); a backend test checks that every code is here.
 */
const TRANSIENT = "The preview could not be fetched right now. The panel tries again by itself; you can also check again in a minute.";
const REFUSED = "The preview that came with this release was refused because it is damaged or unsafe. The platform team has to publish it again.";

export const PREVIEW_REASONS: Record<string, string> = {
  none: "No preview for this release",
  pending: "The preview of the newest release is being prepared. Check again in a minute.",
  unsigned_release: "The newest release is not signed, so its preview is not used.",
  bad_field: REFUSED, too_big: REFUSED, size_mismatch: REFUSED, sha_mismatch: REFUSED, bad_archive: REFUSED,
  unpacks_too_big: REFUSED, too_many_files: REFUSED, not_regular: REFUSED, bad_name: REFUSED, bad_type: REFUSED, no_index: REFUSED,
  network: TRANSIENT, unauthorized: TRANSIENT, not_found: TRANSIENT, bad_response: TRANSIENT, not_configured: TRANSIENT,
  no_release_json: TRANSIENT, redirect: TRANSIENT,
};

export function previewReason(code: string): string {
  return PREVIEW_REASONS[code] ?? "No preview for this release";
}
