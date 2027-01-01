import type { BadgeTone } from "@/components/ui/status-badge";

import type { Release } from "./releasesApi";

/** What the row says of a release: its own readiness (the pre-checks' rule), never a promise about one client. */
export function releaseState(release: Release, newest: boolean): { tone: BadgeTone; word: string; why?: string } {
  if (release.integrity_alert) return { tone: "bad", word: "Not safe: its tag moved", why: "Its tag points to other code than when it was first seen. Do not deploy it." };
  if (release.withdrawn) return { tone: "bad", word: "Withdrawn", why: "Somebody withdrew it, so it cannot be deployed." };
  if (release.prerelease) return { tone: "neutral", word: "Trial release", why: "A trial release is not deployed to clients." };
  if (!release.ready) return { tone: "warn", word: "Not ready", why: NOT_READY[release.not_ready_reason ?? ""] ?? "It is not ready to deploy yet." };
  return newest ? { tone: "blue", word: "Latest · state" } : { tone: "ok", word: "Ready · state" };
}

/** backend releases/readiness.py REASONS, in words. */
const NOT_READY: Record<string, string> = {
  release_not_available: "It is not a release that can be deployed.",
  release_not_signed: "Its signature is not checked yet, so it cannot go to a live client.",
  release_not_mirrored: "Its files are not copied to our registry yet.",
  release_not_built_for_client: "It is not built for any client yet.",
};

/** The newest release that is not withdrawn, on trial or unsafe: what "latest" means on these pages. The list is newest first. */
export const newestOf = (releases: Release[]) => releases.find((release) => !release.withdrawn && !release.integrity_alert && !release.prerelease);
