import type { OnboardingCheck, OnboardingDetail, RecoveryServer } from "./onboardingApi";

/**
 * Where the company recovery key stands for this client, from the setup itself. Null when the panel does not say (an
 * older one) or none is set: the step then has its check's sentence alone.
 */
export function recoveryOf({ recovery_key: key, recovery_servers: servers = [] }: OnboardingDetail): { fingerprint: string; servers: RecoveryServer[] } | null {
  return key ? { fingerprint: key.fingerprint, servers } : null;
}

/** The step's check, as the setup itself knows it: a panel that names the key, or says there is none, is right about it now. */
export function recoveryCheck(detail: OnboardingDetail, check: OnboardingCheck | undefined): OnboardingCheck | undefined {
  if (detail.recovery_key === undefined) return check;
  const place = { step: "recovery_key", optional: check?.optional, number: check?.number };
  if (detail.recovery_key) return { ...place, code: "recovery_key_set", status: "ok" };
  return { ...place, code: detail.recovery_key_invalid ? "recovery_key_invalid" : "recovery_key_missing", status: "blocked" };
}

/** Locked with the key that is set now. A panel that does not say with which key gives the day for that one only. */
export const isCurrent = (server: RecoveryServer) => server.sealed_with === "current" || (server.sealed_with === undefined && Boolean(server.sealed_at));

/** Whether a server is still locked with an earlier key of the company: the owners must keep that key too. */
export const needsOlderKey = (servers: RecoveryServer[]) => servers.some((server) => server.sealed_with === "older");

/** Whether a server is known to have the key: its own line then says so, in place of the check's sentence. */
export const isKeyOnServers = (detail: OnboardingDetail) => Boolean(recoveryOf(detail)?.servers.some(isCurrent));

/**
 * What a server's line says: a title over its name, or a few words `beside` it. One with no known key is one that Prepare
 * has not reached yet, or one in use that was prepared before the panel recorded this: the line gives no reason, and never
 * says that the key is missing.
 */
export function serverWords(server: RecoveryServer): { title?: string; beside?: string } {
  const { sealed_with, status } = server;
  if (isCurrent(server)) return { title: "The company recovery key was added to this server" };
  if (sealed_with === "older") return { title: "This server is locked with the company's old key" };
  if (status === "planned" || status === "provisioned") return { beside: "It is added with Prepare" };
  return { title: "Not recorded yet for this server" };
}
