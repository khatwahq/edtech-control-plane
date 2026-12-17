import type { Release } from "./releasesApi";

/** Where a release's registry copy stands, as the Releases page shows it (R2). */
export type MirrorPhase = "queued" | "running" | "mirrored" | "failed" | "none";

/** A queued or running mark older than this is a run the worker lost or the time limit killed (the server's STALE_AFTER,
 * 32 minutes): the page stops waiting for it, and the server takes a new "Mirror now" again. */
export const STALE_MS = 32 * 60 * 1000;

/** How often the page reads a queued or running release again. */
export const MIRROR_POLL_MS = 2000;

function fresh(value: string | null, now: number): boolean {
  if (!value) return false;
  const at = Date.parse(value);
  return Number.isFinite(at) && now - at < STALE_MS;
}

export function mirrorPhase(release: Release, now: number = Date.now()): MirrorPhase {
  if (fresh(release.mirror_started_at, now)) return "running";
  if (fresh(release.mirror_queued_at, now)) return "queued";
  if (release.mirror_state === "mirrored") return "mirrored";
  if (release.mirror_state === "failed" || release.mirror_state === "refused") return "failed";
  return "none";
}

export function mirrorActive(release: Release | undefined): boolean {
  if (!release) return false;
  const phase = mirrorPhase(release);
  return phase === "queued" || phase === "running";
}

/** The fixed codes of a refused or failed run (releases.mirroring, releases.mirror), in plain words. */
const REASONS: Record<string, string> = {
  signature_not_verified:
    "Signature not verified: this release is not signed with the panel's release key, so nothing was copied. Ask the developer to sign it, then mirror it again.",
  release_signature_mismatch:
    "Signature not verified: the release's signature does not match the panel's release key. The platform may have been uploading it: try again in a few minutes, and tell the developer if it stays.",
  release_signature_persistently_invalid:
    "The release's signature has failed again and again. Treat it as tampered with and do not deploy it.",
  not_configured: "The mirror is not set up on this panel (a setting is missing on the host).",
  network: "GitHub or the registry could not be reached. Try again later.",
  unauthorized: "GitHub refused the panel's read token.",
  not_found: "GitHub has no such release.",
  no_release_json: "The release has no release file on GitHub. Tell the developer.",
  redirect: "GitHub sent the download somewhere the panel does not allow. Tell the developer.",
  registry_unreadable: "The registry or GHCR could not be read (a token or the registry login).",
  copy_failed: "An image could not be copied into the registry. Try again; if it stays, check the registry.",
  time_limit: "The run took too long and was stopped. Try again.",
  no_result: "The run was stopped before it finished. Try again.",
  superseded: "A later run took over from this one.",
  withdrawn: "The release is withdrawn, so it is not mirrored.",
  tag_moved: "The release's tag moved on GitHub, so it is not mirrored.",
  mirror_running: "Another run of this release was under way.",
  rebuild_pending_blocks:
    "A client's rebuild of this release is waiting for an Owner. Accept it below; the newer file is mirrored after that.",
};

/** The sentence for a run's code: a mirror rule's refusal (critical) for any code this page does not list. */
export function mirrorReason(code: string): string {
  const known = Object.hasOwn(REASONS, code) ? REASONS[code] : undefined;
  if (known) return known;
  return `A mirror rule refused this release (${code}). Do not deploy it: the alert says what to check.`;
}

/** The refusals of "Mirror now" itself, in words. */
export const MIRROR_NOW_REFUSALS: Record<string, string> = {
  signature_not_verified:
    "Not mirrored: this release is not signed with the panel's release key. Ask the developer to sign it, then mirror it again.",
  mirror_running: "A run of this release is already queued or under way. Its progress is shown here.",
  withdrawn: "A withdrawn release is not mirrored.",
};
