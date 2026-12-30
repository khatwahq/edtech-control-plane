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
  return detail.recovery_key ? { ...place, code: "recovery_key_set", status: "ok" } : { ...place, code: "recovery_key_missing", status: "blocked" };
}

/** Whether a server is known to have the key: its own line then says so, in place of the check's sentence. */
export const isKeyOnServers = (detail: OnboardingDetail) => Boolean(recoveryOf(detail)?.servers.some((server) => server.sealed_at));

/**
 * What a server's line says: a title over its name, or a few words `beside` it. With no day it is one that Prepare has not reached yet, or one prepared before the panel
 * recorded this; only its status tells. Without a status it says that nothing is recorded, never that the key is missing.
 */
export function serverWords({ sealed_at, status }: RecoveryServer): { title?: string; beside?: string; note?: string } {
  if (sealed_at) return { title: "The company recovery key was added to this server" };
  if (status === "planned" || status === "provisioned") return { beside: "It is added with Prepare" };
  const prepared = status === "ready" || status === "maintenance";
  return { title: "Not recorded yet for this server", note: prepared ? "It was prepared before the panel started to record this." : undefined };
}
